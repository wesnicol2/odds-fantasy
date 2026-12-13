"""Playoff DST matchup index; separate from weekly market-derived DEF projections."""

from __future__ import annotations

import datetime as dt
import math
from collections import defaultdict
from statistics import mean

from . import advisor_data, odds_client, perf, services, sleeper_api
from .config import SLEEPER_TO_ODDSAPI_TEAM
from .defense import opponent_implied_breakdown
from .lineup import IGNORED_SLOTS

StarterEvidence = tuple[str, dict[str, list[str]] | None, bool]

WEEKS = (16, 17)
TEAMS = SLEEPER_TO_ODDSAPI_TEAM
TEAM_ALIASES = {"LA": "LAR", "JAC": "JAX", "WSH": "WAS", "AZ": "ARI"}
TEAM_NAMES = {name.casefold(): abbr for abbr, name in TEAMS.items()}
REFERENCE_PPG = 40.0  # Index origin, not projected points.
TREND_WEIGHT = 0.2
TREND_CAP = 2.0
CONFLICT_PENALTY = 2.0
SIGNAL_BOOSTS = {
    "qb": {"backup": 2.0, "limited": 1.0, "changed": 0.5},
    "ol": {"significant": 1.5},
    "coaching": {"changed": 0.5},
}
NOTE = (
    "Higher is better; this heuristic is not a fantasy-point projection. "
    "Matchup index = 40 - weighted recent team PPG + capped decline bonus + "
    "QB/OL/coaching adjustments - starter conflict penalty. Combined index weights "
    "the weaker week 75% and stronger week 25%. Unknown evidence has no adjustment. "
    "Season rank and betting lines are context only. Team scores include defensive and special-teams scoring."
)


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _history(games: list[dict], week: int) -> dict[str, list[float]]:
    """Completed regular-season scores strictly before the target week."""
    result: dict[str, list[float]] = defaultdict(list)
    ordered = sorted(games, key=lambda game: (game.get("week") or 0, game.get("game_date") or ""))
    for game in ordered:
        game_week = game.get("week")
        if not isinstance(game_week, int) or not 1 <= game_week < week or not game.get("completed"):
            continue
        for side in ("home", "away"):
            team, score = game.get(f"{side}_team"), game.get(f"{side}_score")
            if team in TEAMS and _number(score) and score >= 0:
                result[team].append(float(score))
    return result


def _form(scores: list[float]) -> tuple[float | None, float | None, list[float]]:
    recent = scores[-4:]
    if len(recent) < 3:
        return None, None, recent
    weights = list(range(1, len(recent) + 1))
    weighted = sum(score * weight for score, weight in zip(recent, weights, strict=True)) / sum(
        weights
    )
    # Negative means a decline; a modest additional nudge rewards detection
    # of recent deterioration rather than making an abrupt change dominate.
    trend = mean(recent[-2:]) - mean(recent[:-2])
    return weighted, trend, recent


def _season_ranks(history: dict[str, list[float]], expected_games: int = 0) -> dict[str, int]:
    averages = {team: mean(scores) for team, scores in history.items() if scores}
    # A partial schedule is not a full league ranking.
    if set(averages) != set(TEAMS) or any(
        len(scores) < expected_games for scores in history.values()
    ):
        return {}
    return {
        team: 1 + sum(other > average for other in averages.values())
        for team, average in averages.items()
    }


def _signal(signals: dict, opponent: str | None, week: int, kind: str) -> dict:
    unknown = {"status": "unknown", "detail": "No verified evidence for this week.", "source": None}
    by_week = signals.get(opponent, {}) or {}
    evidence = (by_week.get(week) or by_week.get(str(week)) or {}).get(kind)
    if not isinstance(evidence, dict):
        return unknown
    return {**unknown, **evidence}


def _score(
    recent_ppg: float | None,
    trend: float | None,
    signals: dict[str, dict],
    conflict_players: list[str] | None,
) -> tuple[float | None, dict | None]:
    if recent_ppg is None or trend is None:
        return None, None
    decline = round(min(TREND_CAP, max(0.0, -trend * TREND_WEIGHT)), 2)
    base = round(REFERENCE_PPG - recent_ppg, 2)
    boosts = {
        kind: SIGNAL_BOOSTS[kind].get(signal.get("status"), 0.0) for kind, signal in signals.items()
    }
    penalty = CONFLICT_PENALTY if conflict_players else 0.0
    score = round(base + decline + sum(boosts.values()) - penalty, 2)
    return score, {
        "base": base,
        "decline_bonus": decline,
        "qb_bonus": boosts["qb"],
        "ol_bonus": boosts["ol"],
        "coaching_bonus": boosts["coaching"],
        "conflict_penalty": penalty,
    }


def build_advisor(
    data: dict,
    ownership: dict[str, dict] | None = None,
    starters: dict[int, StarterEvidence] | None = None,
    odds: dict[tuple[int, str], dict] | None = None,
) -> list[dict]:
    """Rank every NFL DST, without silently imputing missing schedule or form."""
    games = data.get("games") or []
    signals = data.get("signals") or {}
    starters = starters or {}
    odds = odds or {}
    schedule: dict[tuple[int, str], tuple[str, dict]] = {}
    for game in games:
        week = game.get("week")
        home, away = game.get("home_team"), game.get("away_team")
        if week in WEEKS and home in TEAMS and away in TEAMS:
            schedule[(week, home)] = (away, game)
            schedule[(week, away)] = (home, game)
    histories = {week: _history(games, week) for week in WEEKS}
    # A bye and an in-progress latest slate can account for at most two
    # fewer finished games than the latest scored week. Do not call a feed
    # with more sparse history a season-long league ranking.
    ranks = {
        week: _season_ranks(
            histories[week],
            max(
                (
                    game["week"] - 2
                    for game in games
                    if isinstance(game.get("week"), int)
                    and game["week"] < week
                    and game.get("completed")
                    and _number(game.get("home_score"))
                    and _number(game.get("away_score"))
                ),
                default=0,
            ),
        )
        for week in WEEKS
    }

    rows = []
    for team, defense in TEAMS.items():
        matchups = []
        scores = []
        for week in WEEKS:
            opponent, game = schedule.get((week, team), (None, {}))
            recent_ppg, trend, recent = _form(histories[week].get(opponent, []))
            evidence = {kind: _signal(signals, opponent, week, kind) for kind in SIGNAL_BOOSTS}
            conflict_basis, by_team, complete = starters.get(week, ("unknown", None, False))
            conflicts = (
                by_team.get(opponent, [] if complete else None)
                if by_team is not None and opponent
                else None
            )
            score, adjustments = _score(recent_ppg, trend, evidence, conflicts)
            if score is not None:
                scores.append(score)
            market = odds.get((week, team), {})
            matchups.append(
                {
                    "week": week,
                    "opponent": TEAMS.get(opponent),
                    "opponent_abbr": opponent,
                    "game_date": game.get("game_date"),
                    "recent_ppg": round(recent_ppg, 2) if recent_ppg is not None else None,
                    "recent_games": len(recent),
                    "recent_scores": recent,
                    "trend": round(trend, 2) if trend is not None else None,
                    "season_rank": ranks[week].get(opponent),
                    **evidence,
                    "conflict_players": conflicts,
                    "conflict_basis": conflict_basis if conflicts is not None else "unknown",
                    "implied_total": market.get("median"),
                    "book_count": market.get("book_count", 0),
                    "score": round(score, 2) if score is not None else None,
                    "score_adjustments": adjustments,
                }
            )
        owner = (ownership or {}).get(team, {})
        combined = (
            round(min(scores) * 0.75 + max(scores) * 0.25, 2) if len(scores) == len(WEEKS) else None
        )
        rows.append(
            {
                "defense": defense,
                "abbr": team,
                "rank": None,
                "combined_score": combined,
                "availability": owner.get(
                    "availability", "available" if ownership is not None else "unknown"
                ),
                "owner": owner.get("owner"),
                "matchups": matchups,
            }
        )

    rows.sort(
        key=lambda row: (
            row["combined_score"] is None,
            -(row["combined_score"] or 0),
            row["defense"],
        )
    )
    previous_score = None
    previous_rank = None
    for position, row in enumerate(rows, 1):
        score = row["combined_score"]
        if score is not None:
            rank = previous_rank if score == previous_score else position
            row["rank"] = rank
            previous_score, previous_rank = score, rank
    return rows


def _team_code(value: object) -> str | None:
    name = str(value or "").strip()
    code = TEAM_ALIASES.get(name.upper(), name.upper())
    return code if code in TEAMS else TEAM_NAMES.get(name.casefold())


def _player_team(player: dict) -> str | None:
    return _team_code(player.get("team"))


def _starter_teams(
    starter_ids: list | None, players: dict, current_ids: set[str], expected_slots: int
) -> tuple[dict[str, list[str]] | None, bool]:
    """Retain known conflicts, but never imply a partial lineup is conflict-free."""
    if not isinstance(starter_ids, list) or not starter_ids:
        return None, False
    complete = len(starter_ids) >= expected_slots
    by_team: dict[str, list[str]] = defaultdict(list)
    for raw in starter_ids:
        player_id = str(raw)
        if player_id in ("0", "", "None") or player_id not in current_ids:
            complete = False
            continue
        player = players.get(player_id) or {}
        position = player.get("position")
        if _team_code(player_id) or (position and position not in {"QB", "RB", "WR", "TE"}):
            continue
        team = _player_team(player)
        if not position or not team:
            complete = False
            continue
        name = player.get("full_name") or " ".join(
            value for key in ("first_name", "last_name") if (value := player.get(key))
        )
        by_team[team].append(str(name or player_id))
    return (dict(by_team), complete) if by_team else (None, False)


def _league_context(
    username: str, season: str, league_id: str | None, roster_id: int | None
) -> tuple[str, dict | None, dict, list[str]]:
    """Read one live Sleeper roster snapshot for ownership and provisional starters."""
    issues: list[str] = []
    starters = {}
    owner_id = None
    try:
        if not league_id:
            league_id, owner_id = sleeper_api.get_league_id_for_user(username, season)
        if not league_id:
            return (
                season,
                None,
                starters,
                ["No Sleeper league available for ownership or conflicts."],
            )
        league = sleeper_api.get_league(league_id)
        season = str(league.get("season") or season)
        rosters = sleeper_api.get_league_rosters(league_id)
        if not isinstance(rosters, list) or not rosters:
            raise ValueError("No valid league roster snapshot")
    except Exception as exc:
        return season, None, starters, [f"Sleeper league unavailable ({type(exc).__name__})."]
    selected = next(
        (
            roster
            for roster in rosters
            if (
                str(roster.get("roster_id")) == str(roster_id)
                if roster_id is not None
                else owner_id is not None and roster.get("owner_id") == owner_id
            )
        ),
        None,
    )
    try:
        users = sleeper_api.get_league_users(league_id) or []
        display_by_owner = {
            user.get("user_id"): user.get("display_name") or user.get("username") for user in users
        }
    except Exception:
        display_by_owner = {}
    try:
        players = sleeper_api.get_players()
        if not isinstance(players, dict):
            raise ValueError("Player directory unavailable")
    except Exception as exc:
        players = {}
        issues.append(
            f"Sleeper player directory unavailable ({type(exc).__name__}); offensive starter conflicts may be unknown."
        )

    ownership = {}
    # Defense player IDs are their NFL team abbreviations in Sleeper; the
    # directory is a fallback rather than a requirement to identify ownership.
    for roster in rosters:
        roster_name = (
            (roster.get("metadata") or {}).get("team_name")
            or display_by_owner.get(roster.get("owner_id"))
            or f"Team {roster.get('roster_id')}"
        )
        for raw in roster.get("players") or []:
            player_id = str(raw)
            player = players.get(player_id) or {}
            team = _team_code(player_id)
            if team is None and player.get("position") == "DEF":
                team = _player_team(player)
            if team:
                ownership[team] = {
                    "availability": "yours" if roster is selected else "taken",
                    "owner": roster_name,
                }

    if selected is None:
        issues.append("Selected Sleeper roster unavailable; starter conflicts cannot be evaluated.")
        return season, ownership, starters, issues

    ids = {str(player_id) for player_id in selected.get("players") or []}
    expected_slots = sum(slot not in IGNORED_SLOTS for slot in league.get("roster_positions") or [])
    current, current_complete = _starter_teams(
        selected.get("starters"), players, ids, expected_slots
    )
    for week in WEEKS:
        actual = None
        actual_complete = False
        try:
            matchups = sleeper_api.get_league_matchups(league_id, week)
            if isinstance(matchups, list):
                matchup = next(
                    (
                        row
                        for row in matchups
                        if str(row.get("roster_id")) == str(selected.get("roster_id"))
                    ),
                    None,
                )
                if matchup:
                    actual, actual_complete = _starter_teams(
                        matchup.get("starters"), players, ids, expected_slots
                    )
        except Exception:
            pass
        starters[week] = (
            ("week_starters", actual, actual_complete)
            if actual is not None
            else ("current_starters", current, current_complete)
            if current is not None
            else ("unknown", None, False)
        )
    if any(basis != "week_starters" or not complete for basis, _, complete in starters.values()):
        issues.append(
            "Future Sleeper lineups may not be posted; available current roster starters are "
            "provisional conflict indicators, not playoff lineup projections."
        )
    return season, ownership, starters, issues


def _date(value: str | None) -> dt.date | None:
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _playoff_odds(
    games: list[dict], region: str, mode: str
) -> tuple[dict[tuple[int, str], dict], list[str]]:
    """Reuse the weekly defense provider cache for the exact scheduled games."""
    relevant = [
        game
        for game in games
        if game.get("week") in WEEKS and not game.get("completed") and _date(game.get("game_date"))
    ]
    if not relevant:
        return {}, []
    try:
        events = odds_client.get_nfl_events(regions=region, mode=mode)
    except Exception as exc:
        return {}, [f"Supplementary betting lines unavailable ({type(exc).__name__})."]

    matching: dict[str, tuple[dict, dict]] = {}
    for game in relevant:
        game_date = _date(game.get("game_date"))
        candidates = []
        for event in events or []:
            event_date = _date(event.get("commence_time"))
            if (
                event.get("id")
                and _team_code(event.get("home_team")) == game.get("home_team")
                and _team_code(event.get("away_team")) == game.get("away_team")
                and event_date
                and game_date
                and abs((event_date - game_date).days) <= 1
            ):
                candidates.append(event)
        if len(candidates) == 1:
            event = candidates[0]
            matching[event["id"]] = (event, game)
    lines = services._fetch_game_lines([event for event, _ in matching.values()], mode, region)
    output = {}
    for event_id, (event, game) in matching.items():
        for team, opponent in (
            (game.get("home_team"), event.get("away_team")),
            (game.get("away_team"), event.get("home_team")),
        ):
            breakdown = opponent_implied_breakdown(lines.get(event_id), opponent)
            # The canonical market uses full names; an aliased event may
            # still carry full names inside its bookmaker outcomes.
            canonical = TEAMS.get(_team_code(opponent))
            if breakdown["median"] is None and canonical and canonical != opponent:
                breakdown = opponent_implied_breakdown(lines.get(event_id), canonical)
            output[(game["week"], team)] = breakdown
    issues = []
    if len(matching) < len(relevant) or any(row["median"] is None for row in output.values()):
        issues.append(
            "Some playoff betting lines are not posted, are not cached, or could not be retrieved. "
            "Their absence does not affect ranking."
        )
    return output, issues


@perf.timed("defense.advisor")
def list_defense_advisor(
    username: str,
    season: str,
    week: str = "this",
    fresh: bool = False,
    cache_mode: str = "auto",
    region: str = "us",
    league_id: str | None = None,
    roster_id: int | None = None,
) -> dict:
    """Week 16/17 only; the shared calendar-week parameter is intentionally ignored."""
    mode = "fresh" if fresh else cache_mode
    if mode not in {"auto", "fresh", "cache"}:
        return {"error": "invalid_odds_data_mode"}
    season, ownership, starters, issues = _league_context(username, season, league_id, roster_id)
    try:
        data = advisor_data.load_advisor_data(season, fresh=fresh, cache_mode=mode)
    except Exception as exc:
        data = {"issues": [f"NFL advisor data unavailable ({type(exc).__name__})."]}
    odds, odds_issues = _playoff_odds(data.get("games") or [], region, mode)
    defenses = build_advisor(data, ownership, starters, odds)
    if not any(row["rank"] is not None for row in defenses):
        issues.append(
            "No defenses have enough completed scores and scheduled opponents for both playoff weeks."
        )
    return {
        "season": season,
        "weeks": list(WEEKS),
        "as_of": data.get("as_of"),
        "source_timestamps": data.get("source_timestamps") or {},
        "issues": [*issues, *(data.get("issues") or []), *odds_issues],
        "note": NOTE,
        "defenses": defenses,
    }
