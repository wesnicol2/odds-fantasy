"""Independent, public NFL data for the two-week Defense Advisor.

The nflverse schedules feed reports final *team* scores, including defensive
and special-teams scores. They are a proxy for offensive form, not exact
points allowed under a fantasy DST scoring rule. No bookmaker queries here.

Sources and schemas:
- https://nflreadr.nflverse.com/articles/dictionary_schedules.html
- https://nflreadr.nflverse.com/articles/dictionary_injuries.html
- https://nflreadr.nflverse.com/articles/dictionary_snap_counts.html
- https://nflreadr.nflverse.com/reference/load_rosters_weekly.html
"""

from __future__ import annotations

import csv
import datetime as dt
import gzip
import io
import re
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from functools import partial

import requests

from . import perf, sleeper_api
from .config import SLEEPER_TO_ODDSAPI_TEAM
from .provider_cache import JsonProviderCache

GAMES_URL = "https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv"
RELEASE_URL = "https://github.com/nflverse/nflverse-data/releases/download"
SCHEDULE_SOURCE = "nflverse game schedule/results"
INJURIES_SOURCE = "nflverse official injury reports"
SNAPS_SOURCE = "nflverse offensive snap counts"
ROSTERS_SOURCE = "nflverse weekly NFL rosters"
CACHE_TTL = 4 * 60 * 60
_CACHE = JsonProviderCache("defense_advisor_nflverse", CACHE_TTL)
PLAYOFF_WEEKS = (16, 17)
_OL_POSITIONS = frozenset({"OL", "C", "G", "OG", "LG", "RG", "T", "OT", "LT", "RT"})
_TEAM_ALIASES = {"LA": "LAR", "JAC": "JAX", "WSH": "WAS", "AZ": "ARI"}
_MISSING = {"", "NA", "N/A", "NULL", "NONE"}


def _text(value: object) -> str | None:
    value = str(value or "").strip()
    return None if value.upper() in _MISSING else value


def _team(value: object) -> str | None:
    code = (_text(value) or "").upper()
    code = _TEAM_ALIASES.get(code, code)
    return code if code in SLEEPER_TO_ODDSAPI_TEAM else None


def _integer(value: object) -> int | None:
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return None


def _name_key(value: object) -> str:
    name = (_text(value) or "").casefold()
    name = re.sub(r"\b(?:jr\.?|sr\.?|ii|iii|iv)$", "", name)
    return re.sub(r"[^a-z0-9]", "", name)


def _date(value: object) -> str | None:
    value = _text(value)
    try:
        return dt.date.fromisoformat((value or "")[:10]).isoformat()
    except ValueError:
        return None


def _csv_rows(content: bytes, required: set[str]):
    if content.startswith(b"\x1f\x8b"):
        content = gzip.decompress(content)
    reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig")))
    if not required.issubset(reader.fieldnames or []):
        raise ValueError("unexpected CSV schema")
    yield from reader


def parse_games(content: bytes, season: str, *, today: dt.date | None = None) -> list[dict]:
    """Normalize nflverse regular-season results; preserve scheduled games without scores."""
    today = today or dt.datetime.now(dt.UTC).date()
    result = []
    required = {
        "season",
        "week",
        "game_type",
        "gameday",
        "home_team",
        "away_team",
        "home_score",
        "away_score",
    }
    for row in _csv_rows(content, required):
        if row["season"] != str(season) or row["game_type"] != "REG":
            continue
        home, away = _team(row["home_team"]), _team(row["away_team"])
        week, date = _integer(row["week"]), _date(row["gameday"])
        if not home or not away or home == away or week is None or not 1 <= week <= 18 or not date:
            continue
        home_score, away_score = _integer(row["home_score"]), _integer(row["away_score"])
        completed = (
            home_score is not None
            and home_score >= 0
            and away_score is not None
            and away_score >= 0
            and date <= today.isoformat()
        )
        result.append(
            {
                "week": week,
                "home_team": home,
                "away_team": away,
                "game_date": date,
                "completed": completed,
                "home_score": home_score if completed else None,
                "away_score": away_score if completed else None,
                "home_qb": _text(row.get("home_qb_name")),
                "away_qb": _text(row.get("away_qb_name")),
                "home_coach": _text(row.get("home_coach")),
                "away_coach": _text(row.get("away_coach")),
            }
        )
    return sorted(result, key=lambda row: (row["week"], row["game_date"], row["home_team"]))


def parse_injuries(content: bytes, season: str) -> list[dict]:
    result = []
    required = {
        "season",
        "team",
        "week",
        "position",
        "full_name",
        "report_status",
        "practice_status",
    }
    for row in _csv_rows(content, required):
        # Current and historical nflverse releases have used both column names.
        game_type = row.get("game_type") or row.get("season_type")
        if row["season"] != str(season) or game_type != "REG":
            continue
        team, week = _team(row["team"]), _integer(row["week"])
        position, name = (_text(row["position"]) or "").upper(), _text(row["full_name"])
        if not team or week is None or not 1 <= week <= 18 or not name:
            continue
        # Keep all positions to distinguish a real team report from missing data.
        result.append(
            {
                "team": team,
                "week": week,
                "position": position,
                "name": name,
                "report_status": _text(row["report_status"]),
                "practice_status": _text(row["practice_status"]),
                "injury": _text(row.get("report_primary_injury"))
                or _text(row.get("practice_primary_injury")),
                "date_modified": _text(row.get("date_modified")),
            }
        )
    return result


def parse_snaps(content: bytes, season: str) -> list[dict]:
    result = []
    required = {"season", "game_type", "week", "player", "position", "team", "offense_pct"}
    for row in _csv_rows(content, required):
        if row["season"] != str(season) or row["game_type"] != "REG":
            continue
        position = (_text(row["position"]) or "").upper()
        if position not in _OL_POSITIONS:
            continue
        team, name, week = _team(row["team"]), _text(row["player"]), _integer(row["week"])
        try:
            pct = float(row["offense_pct"])
        except (TypeError, ValueError):
            continue
        if not team or not name or week is None or not 1 <= week <= 18 or not 0 <= pct <= 1:
            continue
        result.append(
            {"team": team, "week": week, "name": name, "position": position, "offense_pct": pct}
        )
    return result


def parse_rosters(content: bytes, season: str) -> list[dict]:
    """Keep explicit injury reserve statuses; a generic reserve list is not IR."""
    result = []
    required = {"season", "week", "team", "position", "full_name", "status"}
    for row in _csv_rows(content, required):
        if row["season"] != str(season) or (row.get("game_type") or "REG") != "REG":
            continue
        team, week = _team(row["team"]), _integer(row["week"])
        position, name = (_text(row["position"]) or "").upper(), _text(row["full_name"])
        if (
            not team
            or week is None
            or not 1 <= week <= 18
            or not name
            or position not in (_OL_POSITIONS | {"QB"})
        ):
            continue
        status = (_text(row["status"]) or "").casefold()
        code = (_text(row.get("status_description_abbr")) or "").upper()
        # Explicit NFL injury-reserve/PUP statuses only; RES alone proves nothing.
        reserve = code in {"R01", "R04", "R05", "R27", "R47", "R48"} or status in {
            "r/injured",
            "r/injured; dfr",
            "injured reserve",
            "ir",
            "pup",
            "r/pup",
            "r/nfin",
            "r/nfil",
            "r/nfin; dfr",
        }
        result.append(
            {
                "team": team,
                "week": week,
                "position": position,
                "name": name,
                "injury_reserve": reserve,
            }
        )
    return result


def _reserves_for_week(
    rosters: list[dict], team: str, week: int, latest_completed_week: int
) -> tuple[list[dict], int | None]:
    applicable = [
        row
        for row in rosters
        if row["team"] == team and latest_completed_week <= row["week"] <= week
    ]
    if not applicable:
        return [], None
    roster_week = max(row["week"] for row in applicable)
    return [
        row for row in applicable if row["week"] == roster_week and row["injury_reserve"]
    ], roster_week


def _reserve_suffix(roster_week: int, target_week: int) -> str:
    if roster_week == target_week:
        return f"Week {target_week} roster."
    return f"Week {roster_week} roster; Week {target_week} return date not confirmed."


@perf.timed("advisor.download")
def _download(url: str) -> bytes:
    response = requests.get(url, timeout=(5, 20))
    response.raise_for_status()
    return response.content


def _load_dataset(
    season: str, label: str, url: str, parser, mode: str
) -> tuple[list[dict], str | None, str | None]:
    """Cache successful data only. Failed sources never masquerade as empty evidence."""
    key = f"{season}:{label}"
    cached = _CACHE.get(key, mode)
    if cached is not None:
        return cached["rows"], cached["as_of"], None
    if mode == "cache":
        return [], None, f"{label}: no cached public data."
    try:
        rows = parser(_download(url), season)
        if not rows:
            raise ValueError("no regular-season records")
        as_of = dt.datetime.now(dt.UTC).isoformat()
        _CACHE.put(key, {"rows": rows, "as_of": as_of})
        return rows, as_of, None
    except (requests.RequestException, OSError, ValueError, EOFError):
        cached = _CACHE.get(key, "cache") if mode == "auto" else None
        if cached is not None:
            return cached["rows"], cached["as_of"], f"{label}: refresh failed; showing cached data."
        return [], None, f"{label}: public data unavailable."


def _schedule_fallback(season: str) -> list[dict]:
    """Sleeper verifies matchups/status, but we do not infer final scores from its schema."""
    result = []
    for row in sleeper_api.get_nfl_schedule(season, "regular") or []:
        home, away = _team(row.get("home")), _team(row.get("away"))
        week, date = _integer(row.get("week")), _date(row.get("date"))
        if not home or not away or home == away or week is None or not 1 <= week <= 18 or not date:
            continue
        result.append(
            {
                "week": week,
                "home_team": home,
                "away_team": away,
                "game_date": date,
                "completed": str(row.get("status") or "").lower() == "complete",
                "home_score": None,
                "away_score": None,
                "home_qb": None,
                "away_qb": None,
                "home_coach": None,
                "away_coach": None,
            }
        )
    return result


def _evidence(
    status: str, detail: str, source: str, *, projected: bool = False, as_of: str | None = None
) -> dict:
    return {
        "status": status,
        "detail": detail,
        "source": source,
        "projected": projected,
        "as_of": as_of,
    }


def _side(game: dict, team: str) -> str:
    return "home" if game["home_team"] == team else "away"


def _named_history(history: list[dict], team: str, field: str) -> list[tuple[str, dict]]:
    return [(name, game) for game in history if (name := game.get(f"{_side(game, team)}_{field}"))]


def _majority_previous(history: list[tuple[str, dict]], latest_name: str) -> str | None:
    # Compare against the established starter before the current consecutive run.
    # A one-game spot start does not automatically establish a new baseline.
    previous = list(history[:-1])
    while previous and _name_key(previous[-1][0]) == _name_key(latest_name):
        previous.pop()
    if not previous:
        return None
    most_common = Counter(_name_key(name) for name, _ in previous).most_common(1)
    if most_common[0][1] < 2:
        return None
    key = most_common[0][0]
    return next(name for name, _ in previous if _name_key(name) == key)


def _report_for_week(
    injuries: list[dict], team: str, week: int, latest_completed_week: int
) -> tuple[list[dict], int | None]:
    """Select exact-week evidence first; never extrapolate an old report silently."""
    applicable = [row for row in injuries if row["team"] == team and row["week"] <= week]
    if not applicable:
        return [], None
    report_week = max(row["week"] for row in applicable)
    if report_week < latest_completed_week:
        return [], None
    # Some source updates contain more than one record for a player. Prefer the latest.
    latest = {}
    for row in applicable:
        if row["week"] == report_week:
            key = _name_key(row["name"])
            previous = latest.get(key, {})
            if (row.get("date_modified") or "") >= (previous.get("date_modified") or ""):
                latest[key] = row
    return list(latest.values()), report_week


def _report_suffix(report_week: int, target_week: int) -> str:
    if report_week == target_week:
        return f"Week {target_week} report."
    return f"Week {report_week} report; Week {target_week} status not yet confirmed."


def _report_date(rows: list[dict]) -> str | None:
    dates = [row["date_modified"] for row in rows if row.get("date_modified")]
    return max(dates) if dates else None


def _qb_signal(
    team: str,
    week: int,
    target: dict | None,
    history: list[dict],
    report: list[dict],
    report_week: int | None,
    reserves: list[dict],
    roster_week: int | None,
) -> dict:
    source = SCHEDULE_SOURCE if not report else f"{SCHEDULE_SOURCE}; {INJURIES_SOURCE}"
    prior = _named_history(history, team, "qb")
    latest_name, last_game = prior[-1] if prior else (None, {})
    target_name = target.get(f"{_side(target, team)}_qb") if target else None
    candidate = target_name or latest_name
    projected = not (target and target["completed"])
    if not candidate:
        return _evidence(
            "unknown",
            "No named starting quarterback in available game evidence.",
            source,
            projected=projected,
        )
    baseline = _majority_previous(prior, latest_name) if latest_name else None
    if target_name and latest_name and _name_key(target_name) != _name_key(latest_name):
        baseline = latest_name
    # Only a *recent* change matters. Avoid continually penalizing a QB who
    # took over weeks ago: the recent-form metric already reflects that offense.
    last_four = prior[-4:]
    changed = bool(
        baseline and any(_name_key(name) != _name_key(candidate) for name, _ in last_four)
    )
    observed = (
        f"Week {week} schedule lists {candidate} at QB."
        if target_name
        else f"Last observed starter: {candidate} (Week {last_game.get('week')}); Week {week} starter not confirmed."
    )
    as_of = _report_date(report) or last_game.get("game_date")
    if roster_week is not None:
        reserved_names = {_name_key(row["name"]) for row in reserves if row["position"] == "QB"}
        if _name_key(candidate) in reserved_names:
            return _evidence(
                "unknown",
                f"{observed} Listed on injury reserve/PUP; replacement uncertain. {_reserve_suffix(roster_week, week)}",
                f"{source}; {ROSTERS_SOURCE}",
                projected=projected,
                as_of=as_of,
            )
        if baseline and _name_key(baseline) in reserved_names:
            return _evidence(
                "backup",
                f"{observed} Prior starter {baseline} listed on injury reserve/PUP. {_reserve_suffix(roster_week, week)}",
                f"{source}; {ROSTERS_SOURCE}",
                projected=projected,
                as_of=as_of,
            )
    if report_week is not None:
        for row in report:
            if (
                baseline
                and _name_key(row["name"]) == _name_key(baseline)
                and _name_key(candidate) != _name_key(baseline)
                and (row.get("report_status") or "").casefold() == "out"
            ):
                return _evidence(
                    "backup",
                    f"{observed} Prior starter {baseline} listed Out. {_report_suffix(report_week, week)}",
                    source,
                    projected=projected,
                    as_of=as_of,
                )
        for row in report:
            if _name_key(row["name"]) != _name_key(candidate):
                continue
            game_status = (row.get("report_status") or "").casefold()
            practice_status = (row.get("practice_status") or "").casefold()
            if game_status in {"out", "doubtful"}:
                return _evidence(
                    "unknown",
                    f"{observed} Listed {row['report_status']}; replacement uncertain. {_report_suffix(report_week, week)}",
                    source,
                    projected=projected,
                    as_of=as_of,
                )
            if "limited" in practice_status:
                return _evidence(
                    "limited",
                    f"{observed} Limited practice reported; effect on game performance unknown. {_report_suffix(report_week, week)}",
                    source,
                    projected=projected,
                    as_of=as_of,
                )
            if game_status == "questionable" or "did not participate" in practice_status:
                return _evidence(
                    "unknown",
                    f"{observed} Availability uncertain ({row['report_status'] or row['practice_status']}). {_report_suffix(report_week, week)}",
                    source,
                    projected=projected,
                    as_of=as_of,
                )
    if changed:
        return _evidence(
            "changed",
            f"{observed} Recent starter change from {baseline}; cause not established.",
            source,
            projected=projected,
            as_of=as_of,
        )
    if (
        target_name
        and report_week == week
        and len(last_four) >= 3
        and all(_name_key(name) == _name_key(candidate) for name, _ in last_four)
    ):
        return _evidence(
            "clean",
            f"{observed} Same recent starter; no reported limiting practice or Out/Doubtful status in the Week {week} report.",
            source,
            projected=projected,
            as_of=as_of,
        )
    return _evidence(
        "unknown",
        observed + " No target-week stability/health confirmation.",
        source,
        projected=projected,
        as_of=as_of,
    )


def _ol_signal(
    team: str,
    week: int,
    history: list[dict],
    report: list[dict],
    report_week: int | None,
    snaps: list[dict],
    reserves: list[dict],
    roster_week: int | None,
) -> dict:
    source = f"{INJURIES_SOURCE}; {SNAPS_SOURCE}"
    if report_week is None and roster_week is None:
        return _evidence(
            "unknown",
            "No current injury report; future availability unknown.",
            source,
            projected=True,
        )
    weeks = {game["week"] for game in history[-6:]}
    recent = [row for row in snaps if row["team"] == team and row["week"] in weeks]
    as_of = _report_date(report)
    if len({row["week"] for row in recent}) < 2:
        return _evidence(
            "unknown",
            "Insufficient recent offensive-line snap evidence to identify starters.",
            source,
            projected=report_week != week,
            as_of=as_of,
        )
    starter_weeks = defaultdict(set)
    for row in recent:
        if row["offense_pct"] >= 0.6:
            starter_weeks[_name_key(row["name"])].add(row["week"])
    starters = {name for name, played_weeks in starter_weeks.items() if len(played_weeks) >= 2}
    if roster_week is not None:
        injured_regulars = [
            row["name"]
            for row in reserves
            if row["position"] in _OL_POSITIONS and _name_key(row["name"]) in starters
        ]
        if injured_regulars:
            return _evidence(
                "significant",
                f"Recent regular linemen on injury reserve/PUP: {', '.join(injured_regulars)}. {_reserve_suffix(roster_week, week)}",
                f"{SNAPS_SOURCE}; {ROSTERS_SOURCE}",
                projected=roster_week != week,
            )
    if report_week is None:
        return _evidence(
            "unknown",
            "No current injury report; none of the identified regular linemen are listed on injury reserve/PUP in the latest available roster.",
            f"{SNAPS_SOURCE}; {ROSTERS_SOURCE}",
            projected=True,
        )
    adverse = []
    questionable = []
    unmatched = []
    for row in report:
        if row["position"] not in _OL_POSITIONS:
            continue
        status = (row.get("report_status") or "").casefold()
        item = f"{row['name']} ({row['report_status'] or row.get('practice_status') or 'injury report'})"
        if _name_key(row["name"]) not in starters:
            unmatched.append(item)
            continue
        if status in {"out", "doubtful"}:
            adverse.append(item)
        elif status == "questionable":
            questionable.append(item)
    if adverse or len(questionable) >= 2:
        return _evidence(
            "significant",
            f"Recent regular linemen: {', '.join(adverse + questionable)}. {_report_suffix(report_week, week)}",
            source,
            projected=report_week != week,
            as_of=as_of,
        )
    if questionable or unmatched:
        detail = f"Reported linemen: {', '.join(questionable + unmatched)}. Starter role or effect unresolved. {_report_suffix(report_week, week)}"
        return _evidence("unknown", detail, source, projected=report_week != week, as_of=as_of)
    if report_week == week and len(starters) >= 5:
        return _evidence(
            "clean",
            f"No Out/Doubtful or multiple Questionable recent regular linemen in Week {week} report; not proof of full health.",
            source,
            as_of=as_of,
        )
    return _evidence(
        "unknown",
        f"No significant recent injury identified in the Week {report_week} report; Week {week} availability not confirmed.",
        source,
        projected=True,
        as_of=as_of,
    )


def _coaching_signal(team: str, week: int, target: dict | None, history: list[dict]) -> dict:
    prior = _named_history(history, team, "coach")[-4:]
    target_name = target.get(f"{_side(target, team)}_coach") if target else None
    projected = not (target and target["completed"])
    names = [name for name, _ in prior]
    if target_name:
        names.append(target_name)
    if len(set(names)) > 1:
        old = next((name for name in reversed(names[:-1]) if name != names[-1]), names[0])
        return _evidence(
            "changed",
            f"Recent head-coach listing changed from {old} to {names[-1]}; reason and coordinator status unknown.",
            SCHEDULE_SOURCE,
            projected=projected,
            as_of=prior[-1][1]["game_date"] if prior else None,
        )
    if len(prior) >= 3 and target_name:
        return _evidence(
            "clean",
            f"{target_name} remains the listed head coach; coordinator and organizational context not covered.",
            SCHEDULE_SOURCE,
            projected=projected,
            as_of=prior[-1][1]["game_date"],
        )
    last = f" Last observed head coach: {names[-1]}." if names else ""
    return _evidence(
        "unknown",
        f"No confirmed Week {week} coaching continuity/instability.{last}",
        SCHEDULE_SOURCE,
        projected=projected,
        as_of=prior[-1][1]["game_date"] if prior else None,
    )


def build_signals(
    games: list[dict], injuries: list[dict], snaps: list[dict], rosters: list[dict] | None = None
) -> dict:
    """Construct separately qualified evidence for each target week and team."""
    result = {}
    for team in SLEEPER_TO_ODDSAPI_TEAM:
        team_games = sorted(
            (row for row in games if team in (row["home_team"], row["away_team"])),
            key=lambda row: (row["week"], row["game_date"]),
        )
        team_signals = {}
        for week in PLAYOFF_WEEKS:
            history = [row for row in team_games if row["completed"] and row["week"] < week]
            target = next((row for row in team_games if row["week"] == week), None)
            latest = history[-1]["week"] if history else 0
            report, report_week = _report_for_week(injuries, team, week, latest)
            reserves, roster_week = _reserves_for_week(rosters or [], team, week, latest)
            team_signals[week] = {
                "qb": _qb_signal(
                    team, week, target, history, report, report_week, reserves, roster_week
                ),
                "ol": _ol_signal(
                    team, week, history, report, report_week, snaps, reserves, roster_week
                ),
                "coaching": _coaching_signal(team, week, target, history),
            }
        result[team] = team_signals
    return result


@perf.timed("advisor.datasets")
def load_advisor_data(season: str, fresh: bool = False, cache_mode: str = "auto") -> dict:
    """Load public sources independently; missing/failed files leave explicit unknowns."""
    season = str(season)
    if not re.fullmatch(r"20\d{2}", season):
        return {
            "games": [],
            "signals": build_signals([], [], []),
            "issues": ["Invalid NFL season."],
            "as_of": None,
        }
    mode = "fresh" if fresh else cache_mode
    loaders = [
        partial(_load_dataset, season, "NFL schedules/results", GAMES_URL, parse_games, mode),
        partial(
            _load_dataset,
            season,
            "NFL injury reports",
            f"{RELEASE_URL}/injuries/injuries_{season}.csv",
            parse_injuries,
            mode,
        ),
        partial(
            _load_dataset,
            season,
            "NFL snap counts",
            f"{RELEASE_URL}/snap_counts/snap_counts_{season}.csv.gz",
            parse_snaps,
            mode,
        ),
        partial(
            _load_dataset,
            season,
            "NFL weekly rosters",
            f"{RELEASE_URL}/weekly_rosters/roster_weekly_{season}.csv.gz",
            parse_rosters,
            mode,
        ),
    ]
    with ThreadPoolExecutor(max_workers=4) as pool:
        games_result, injuries_result, snaps_result, rosters_result = [
            future.result() for future in [perf.submit(pool, loader) for loader in loaders]
        ]
    games, games_at, games_issue = games_result
    injuries, injuries_at, injuries_issue = injuries_result
    snaps, snaps_at, snaps_issue = snaps_result
    rosters, rosters_at, rosters_issue = rosters_result
    issues = [issue for issue in (games_issue, injuries_issue, snaps_issue, rosters_issue) if issue]
    # A partial published schedule may omit specific target weeks. Merge verified
    # Sleeper matchups without replacing any nflverse scores or named evidence.
    if mode != "cache" and any(
        len(
            {row["home_team"] for row in games if row["week"] == week}
            | {row["away_team"] for row in games if row["week"] == week}
        )
        < len(SLEEPER_TO_ODDSAPI_TEAM)
        for week in PLAYOFF_WEEKS
    ):
        with suppress(requests.RequestException, OSError, ValueError):
            fallback = _schedule_fallback(season)
            known = {
                (row["week"], team)
                for row in games
                for team in (row["home_team"], row["away_team"])
            }
            supplemental = [
                row
                for row in fallback
                if all(
                    (row["week"], team) not in known
                    for team in (row["home_team"], row["away_team"])
                )
            ]
            if supplemental:
                games = sorted(
                    games + supplemental,
                    key=lambda row: (row["week"], row["game_date"], row["home_team"]),
                )
                issues.append(
                    "Some matchups use the Sleeper schedule only; final score, quarterback and coaching evidence are unavailable for those games."
                )
                if not games_at:
                    games_at = dt.datetime.now(dt.UTC).isoformat()
    if any(
        len(
            {
                team
                for row in games
                if row["week"] == week
                for team in (row["home_team"], row["away_team"])
            }
        )
        < len(SLEEPER_TO_ODDSAPI_TEAM)
        for week in PLAYOFF_WEEKS
    ):
        issues.append("Target-week schedule incomplete; unverified matchups cannot be ranked.")
    return {
        "games": games,
        "signals": build_signals(games, injuries, snaps, rosters),
        "issues": issues,
        "as_of": games_at,
        "source_timestamps": {
            "games": games_at,
            "injuries": injuries_at,
            "snap_counts": snaps_at,
            "weekly_rosters": rosters_at,
        },
    }
