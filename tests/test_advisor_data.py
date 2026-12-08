import datetime as dt
import gzip
from unittest.mock import Mock

import requests

from oddsfantasy import advisor_data as data
from oddsfantasy.provider_cache import JsonProviderCache

GAMES = b"""season,week,game_type,gameday,home_team,away_team,home_score,away_score,home_qb_name,away_qb_name,home_coach,away_coach
2026,12,REG,2026-11-22,KC,LA,21,0,Old QB,A QB,Old Coach,A Coach
2026,13,REG,2026-11-29,KC,BUF,17,14,Old QB,B QB,Old Coach,B Coach
2026,14,REG,2026-12-06,KC,WSH,9,7,New QB,C QB,New Coach,C Coach
2026,16,REG,2026-12-20,KC,JAC,NA,NA,New QB,D QB,New Coach,D Coach
2026,17,REG,2026-12-27,KC,AZ,,,Old QB,E QB,New Coach,E Coach
2026,18,REG,2027-01-03,KC,BUF,30,30,Old QB,B QB,New Coach,B Coach
2025,12,REG,2025-11-20,KC,BUF,30,30,Old QB,B QB,Old Coach,B Coach
2026,4,PRE,2026-08-20,KC,BUF,30,30,Old QB,B QB,Old Coach,B Coach
2026,5,REG,2026-10-20,INVALID,BUF,30,30,Old QB,B QB,Old Coach,B Coach
"""
INJURIES = b"""season,game_type,team,week,position,full_name,report_status,practice_status,date_modified,report_primary_injury
2026,REG,KC,14,QB,Old QB,Out,Did Not Participate,2026-12-05,Shoulder
2026,REG,KC,14,T,Starter T,Out,Did Not Participate,2026-12-05,Knee
2026,REG,KC,14,G,Bench G,Out,Did Not Participate,2026-12-05,Knee
2026,REG,KC,17,QB,Old QB,Questionable,Limited Participation,2026-12-26,Shoulder
2026,REG,KC,17,T,Starter T,,Full Participation,2026-12-26,Knee
2025,REG,KC,17,QB,Other QB,Out,Did Not Participate,2025-12-26,Shoulder
"""
SNAPS = b"""season,game_type,week,player,position,team,offense_pct
2026,REG,12,Starter T,T,KC,0.9
2026,REG,13,Starter T,T,KC,0.8
2026,REG,12,Bench G,G,KC,0.2
2026,REG,13,Bench G,G,KC,0.1
2026,REG,12,QB,QB,KC,1.0
2026,REG,13,Unknown T,T,KC,NA
"""


def test_parse_schedule_preserves_final_zero_score_and_future_unknowns():
    games = data.parse_games(GAMES, "2026", today=dt.date(2026, 12, 7))
    assert len(games) == 6
    assert games[0]["away_team"] == "LAR"
    assert games[0]["away_score"] == 0
    assert games[0]["completed"]
    assert games[2]["away_team"] == "WAS"
    assert games[3]["away_team"] == "JAX"
    assert games[4]["away_team"] == "ARI"
    assert not games[3]["completed"] and games[3]["home_score"] is None
    # Even if a source pre-populates future scores, they cannot count as completed.
    assert not games[5]["completed"] and games[5]["away_score"] is None


def test_parse_injury_and_compressed_snap_rows():
    injuries = data.parse_injuries(INJURIES, "2026")
    snaps = data.parse_snaps(gzip.compress(SNAPS), "2026")
    assert len(injuries) == 5
    assert len(snaps) == 4
    assert snaps[0]["offense_pct"] == 0.9


def test_week_specific_evidence_distinguishes_current_and_future_injuries():
    games = data.parse_games(GAMES, "2026", today=dt.date(2026, 12, 7))
    signals = data.build_signals(
        games, data.parse_injuries(INJURIES, "2026"), data.parse_snaps(SNAPS, "2026")
    )["KC"]
    assert signals[16]["qb"]["status"] == "backup"
    assert "not yet confirmed" in signals[16]["qb"]["detail"]
    assert signals[16]["qb"]["projected"]
    assert signals[16]["ol"]["status"] == "significant"
    assert "Starter T" in signals[16]["ol"]["detail"]
    assert "Bench G" not in signals[16]["ol"]["detail"]
    assert signals[16]["ol"]["projected"]
    assert signals[17]["qb"]["status"] == "limited"
    assert signals[17]["ol"]["status"] == "unknown"
    assert signals[16]["coaching"]["status"] == "changed"
    assert "reason and coordinator status unknown" in signals[16]["coaching"]["detail"]


def test_missing_or_old_injury_reports_do_not_imply_healthy():
    games = data.parse_games(GAMES, "2026", today=dt.date(2026, 12, 7))
    injuries = data.parse_injuries(INJURIES, "2026")
    # Earlier reports are stale relative to completed Week 14.
    stale = [{**row, "week": 12} for row in injuries]
    signals = data.build_signals(games, stale, data.parse_snaps(SNAPS, "2026"))["KC"]
    assert signals[16]["ol"]["status"] == "unknown"
    assert signals[16]["qb"]["status"] == "changed"
    missing = data.build_signals([], [], [])
    assert len(missing) == 32
    assert all(signal["status"] == "unknown" for signal in missing["KC"][16].values())


def test_cache_only_returns_stale_data_without_network(monkeypatch, tmp_path):
    cache = JsonProviderCache("test_advisor", 0)
    cache.path = str(tmp_path / "cache.json")
    monkeypatch.setattr(data, "_CACHE", cache)
    cache.put("2026:example", {"rows": [{"week": 16}], "as_of": "cached"})
    download = Mock(side_effect=AssertionError("no network in cache mode"))
    monkeypatch.setattr(data, "_download", download)
    hit = data._load_dataset("2026", "example", "url", data.parse_games, "cache")
    assert hit == ([{"week": 16}], "cached", None)
    missing = data._load_dataset("2026", "missing", "url", data.parse_games, "cache")
    assert missing[:2] == ([], None)
    assert "no cached" in missing[2]
    download.assert_not_called()


def test_auto_stale_fallback_is_explicit_and_fresh_bypasses_it(monkeypatch, tmp_path):
    cache = JsonProviderCache("test_advisor", 0)
    cache.path = str(tmp_path / "cache.json")
    monkeypatch.setattr(data, "_CACHE", cache)
    cache.put("2026:example", {"rows": [{"week": 16}], "as_of": "cached"})
    monkeypatch.setattr(data, "_download", Mock(side_effect=requests.ConnectionError))
    stale = data._load_dataset("2026", "example", "url", data.parse_games, "auto")
    assert stale[:2] == ([{"week": 16}], "cached")
    assert "showing cached" in stale[2]
    fresh = data._load_dataset("2026", "example", "url", data.parse_games, "fresh")
    assert fresh[:2] == ([], None)
    assert "unavailable" in fresh[2]


def test_partial_schedule_fallback_preserves_source_scores(monkeypatch):
    games = data.parse_games(GAMES, "2026", today=dt.date(2026, 12, 7))

    def load(_season, label, _url, _parser, _mode):
        if label == "NFL schedules/results":
            return games, "cached", None
        return [], None, "source unavailable"

    monkeypatch.setattr(data, "_load_dataset", load)
    monkeypatch.setattr(
        data.sleeper_api,
        "get_nfl_schedule",
        lambda *_: [
            {"week": 12, "home": "KC", "away": "LAR", "date": "2026-11-22", "status": "complete"},
            {"week": 16, "home": "NYJ", "away": "SEA", "date": "2026-12-20", "status": "pre_game"},
            {"week": 16, "home": "KC", "away": "BUF", "date": "2026-12-20", "status": "pre_game"},
        ],
    )
    result = data.load_advisor_data("2026")
    assert len(result["games"]) == len(games) + 1
    assert result["games"][0]["home_score"] == 21
    added = next(game for game in result["games"] if game["home_team"] == "NYJ")
    assert added["home_score"] is None and not added["completed"]
    assert any("Sleeper schedule only" in issue for issue in result["issues"])


def test_schema_error_fails_without_empty_success(monkeypatch, tmp_path):
    cache = JsonProviderCache("test_advisor", 0)
    cache.path = str(tmp_path / "cache.json")
    monkeypatch.setattr(data, "_CACHE", cache)
    monkeypatch.setattr(data, "_download", lambda _: b"garbage,field\n1,2\n")
    result = data._load_dataset("2026", "example", "url", data.parse_games, "auto")
    assert result[:2] == ([], None)
    assert "unavailable" in result[2]
    assert cache.get("2026:example", "cache") is None


def test_injury_reserve_evidence_requires_explicit_status_and_recent_role():
    roster_csv = b"""season,week,team,position,full_name,status,status_description_abbr,game_type
2026,14,KC,QB,Old QB,RES,R01,REG
2026,14,KC,QB,New QB,ACT,A01,REG
2026,14,KC,T,Starter T,R/Injured,R01,REG
2026,14,KC,G,Bench G,RES,,REG
2026,17,KC,QB,Old QB,ACT,A01,REG
2026,17,KC,T,Starter T,ACT,A01,REG
"""
    rosters = data.parse_rosters(gzip.compress(roster_csv), "2026")
    assert not next(row for row in rosters if row["name"] == "Bench G")["injury_reserve"]
    games = data.parse_games(GAMES, "2026", today=dt.date(2026, 12, 7))
    signals = data.build_signals(games, [], data.parse_snaps(SNAPS, "2026"), rosters)["KC"]
    assert signals[16]["qb"]["status"] == "backup"
    assert "injury reserve" in signals[16]["qb"]["detail"]
    assert signals[16]["ol"]["status"] == "significant"
    assert signals[17]["ol"]["status"] == "unknown"
