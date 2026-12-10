import pytest

from oddsfantasy import defense_advisor as advisor
from oddsfantasy import sleeper_api


def game(week, home, away, home_score=None, away_score=None, day=None):
    return {
        "week": week,
        "home_team": home,
        "away_team": away,
        "game_date": day,
        "completed": home_score is not None and away_score is not None,
        "home_score": home_score,
        "away_score": away_score,
    }


def results(team, scores):
    return [game(week, team, "CHI", score, 20) for week, score in enumerate(scores, 10)]


def by_team(rows, team):
    return next(row for row in rows if row["abbr"] == team)


def test_form_decline_and_recent_weighting():
    weighted, trend, recent = advisor._form([99, 30, 30, 10, 10])
    assert weighted == 16
    assert trend == -20
    assert recent == [30, 30, 10, 10]
    assert advisor._form([10, 20])[0] is None
    assert advisor._form([0, 0, 0])[0] == 0


def test_combined_index_prioritizes_both_weeks_and_exposes_adjustments():
    data = {
        "games": [
            *results("NYJ", [10] * 4),
            *results("NYG", [35] * 4),
            *results("BUF", [20] * 4),
            *results("CIN", [20] * 4),
            game(16, "ARI", "NYJ"),
            game(17, "ARI", "NYG"),
            game(16, "DAL", "BUF"),
            game(17, "DAL", "CIN"),
        ]
    }
    rankings = advisor.build_advisor(data)
    assert len(rankings) == 32
    assert by_team(rankings, "DAL")["combined_score"] == 20
    assert by_team(rankings, "ARI")["combined_score"] == 11.25
    assert by_team(rankings, "DAL")["rank"] < by_team(rankings, "ARI")["rank"]
    assert by_team(rankings, "SEA")["rank"] is None
    assert by_team(rankings, "SEA")["availability"] == "unknown"


def test_signals_conflicts_and_odds_are_week_specific():
    data = {
        "games": [
            *results("NYJ", [20] * 4),
            game(16, "ARI", "NYJ"),
            game(17, "ARI", "NYJ"),
        ],
        "signals": {
            "NYJ": {
                16: {
                    "qb": {"status": "backup", "source": "injury report", "detail": "starter out"},
                    "ol": {"status": "significant", "source": "injury report"},
                    "coaching": {"status": "changed", "source": "team announcement"},
                }
            }
        },
    }
    starters = {
        16: ("week_starters", {"NYJ": ["My receiver"]}, True),
        17: ("current_starters", {}, True),
    }
    odds = {(16, "ARI"): {"median": 31.0, "book_count": 2}}
    row = by_team(advisor.build_advisor(data, {}, starters, odds), "ARI")
    assert row["availability"] == "available"
    week16, week17 = row["matchups"]
    assert week16["score"] == 22
    assert week16["score_adjustments"]["conflict_penalty"] == 2
    assert week16["implied_total"] == 31.0
    assert week16["conflict_players"] == ["My receiver"]
    assert week17["qb"]["status"] == "unknown"
    assert week17["score"] == 20
    assert week17["conflict_players"] == []
    assert week17["conflict_basis"] == "current_starters"
    assert row["combined_score"] == 20.5
    assert (
        row["combined_score"]
        == by_team(advisor.build_advisor(data, {}, starters), "ARI")["combined_score"]
    )


def test_incomplete_or_later_scores_do_not_count_as_recent_form():
    data = {
        "games": [
            *results("NYJ", [10, 20]),
            game(14, "NYJ", "CHI", 50),
            game(16, "ARI", "NYJ", 20, 30),
            game(17, "ARI", "NYJ"),
        ]
    }
    row = by_team(advisor.build_advisor(data), "ARI")
    assert row["combined_score"] is None
    week16, week17 = row["matchups"]
    assert week16["recent_games"] == 2
    assert week16["recent_ppg"] is None
    assert week17["recent_games"] == 3
    assert week17["recent_ppg"] == pytest.approx(23.33)


def test_season_ranks_context_only_and_require_full_league():
    full_history = {team: [i] for i, team in enumerate(advisor.TEAMS)}
    ranks = advisor._season_ranks(full_history)
    assert len(ranks) == 32
    assert ranks["WAS"] == 1
    assert not advisor._season_ranks({"ARI": [20]})
    assert not advisor._season_ranks(full_history, expected_games=2)


def test_sleeper_ownership_and_submitted_starters_and_fallback(monkeypatch):
    monkeypatch.setattr(sleeper_api, "get_league", lambda _: {"season": "2025"})
    monkeypatch.setattr(
        sleeper_api,
        "get_league_rosters",
        lambda _: [
            {
                "roster_id": 1,
                "owner_id": "me",
                "players": ["ARI", "p1", "p2"],
                "starters": ["ARI", "p1"],
            },
            {"roster_id": 2, "owner_id": "them", "players": ["ATL"]},
        ],
    )
    monkeypatch.setattr(sleeper_api, "get_league_users", lambda _: [])
    monkeypatch.setattr(
        sleeper_api,
        "get_players",
        lambda: {
            "ARI": {"position": "DEF", "team": "ARI"},
            "p1": {"position": "QB", "team": "NYJ", "full_name": "Current QB"},
            "p2": {"position": "QB", "team": "NYG", "full_name": "Future QB"},
        },
    )
    monkeypatch.setattr(
        sleeper_api,
        "get_league_matchups",
        lambda _, week: [{"roster_id": 1, "starters": ["p2", "ARI"]}] if week == 16 else [],
    )
    season, owners, starters, issues = advisor._league_context("user", "2026", "L1", 1)
    assert season == "2025"
    assert owners["ARI"]["availability"] == "yours"
    assert owners["ATL"]["availability"] == "taken"
    assert starters[16] == ("week_starters", {"NYG": ["Future QB"]}, True)
    assert starters[17] == ("current_starters", {"NYJ": ["Current QB"]}, True)
    assert issues


def test_unknown_ownership_does_not_mark_all_available(monkeypatch):
    def fail(_):
        raise RuntimeError("offline")

    monkeypatch.setattr(sleeper_api, "get_league", fail)
    _, owners, starters, issues = advisor._league_context("user", "2026", "L1", 1)
    assert owners is None
    assert starters == {}
    assert issues
    assert all(
        row["availability"] == "unknown" for row in advisor.build_advisor({}, owners, starters)
    )


def test_odds_only_fetches_exact_scheduled_playoff_events(monkeypatch):
    events = [
        {
            "id": "playoff",
            "home_team": "AZ",
            "away_team": advisor.TEAMS["NYJ"],
            "commence_time": "2026-12-23T20:00:00Z",
        },
        {
            "id": "wrong-week",
            "home_team": advisor.TEAMS["ARI"],
            "away_team": advisor.TEAMS["NYJ"],
            "commence_time": "2026-12-17T20:00:00Z",
        },
    ]
    monkeypatch.setattr(advisor.odds_client, "get_nfl_events", lambda **_: events)

    def fetch(selected, mode, region):
        assert [event["id"] for event in selected] == ["playoff"]
        assert mode == "cache"
        assert region == "us"
        return {
            "playoff": {
                "bookmakers": [
                    {
                        "key": "book",
                        "markets": [
                            {"key": "totals", "outcomes": [{"name": "Over", "point": 44}]},
                            {
                                "key": "spreads",
                                "outcomes": [
                                    {"name": advisor.TEAMS["NYJ"], "point": 8},
                                    {"name": advisor.TEAMS["ARI"], "point": -8},
                                ],
                            },
                        ],
                    }
                ]
            }
        }

    monkeypatch.setattr(advisor.services, "_fetch_game_lines", fetch)
    game_lines, issues = advisor._playoff_odds(
        [game(16, "ARI", "NYJ", day="2026-12-23")], "us", "cache"
    )
    assert not issues
    assert game_lines[(16, "ARI")]["median"] == 18
    assert game_lines[(16, "NYJ")]["median"] == 26


def test_no_odds_request_when_schedule_unavailable(monkeypatch):
    def forbidden(**_):
        pytest.fail("Unexpected odds provider call")

    monkeypatch.setattr(advisor.odds_client, "get_nfl_events", forbidden)
    assert advisor._playoff_odds([], "us", "auto") == ({}, [])


def test_partial_lineup_never_implies_no_conflicts():
    players = {"p1": {"position": "WR", "team": "NYJ", "full_name": "Known WR"}}
    by_team, complete = advisor._starter_teams(["p1", "0"], players, {"p1"}, 2)
    assert by_team == {"NYJ": ["Known WR"]}
    assert not complete
    rows = advisor.build_advisor(
        {
            "games": [
                *results("NYJ", [20] * 4),
                *results("NYG", [20] * 4),
                game(16, "ARI", "NYJ"),
                game(16, "ATL", "NYG"),
            ]
        },
        starters={16: ("week_starters", by_team, complete)},
    )
    first = next(row for row in rows if row["abbr"] == "ARI")
    second = next(row for row in rows if row["abbr"] == "ATL")
    assert first["matchups"][0]["conflict_players"] == ["Known WR"]
    assert second["matchups"][0]["conflict_players"] is None


def test_failed_source_returns_unranked_not_fake_scores(monkeypatch):
    monkeypatch.setattr(
        advisor, "_league_context", lambda *_: ("2025", None, {}, ["League unavailable"])
    )

    def fail(*args, **kwargs):
        raise OSError("offline")

    monkeypatch.setattr(advisor.advisor_data, "load_advisor_data", fail)
    result = advisor.list_defense_advisor("user", "2026", cache_mode="cache")
    assert result["season"] == "2025"
    assert result["as_of"] is None
    assert len(result["defenses"]) == 32
    assert len(result["issues"]) == 3
    assert all(
        row["combined_score"] is None and row["availability"] == "unknown"
        for row in result["defenses"]
    )
