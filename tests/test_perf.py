import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from oddsfantasy import api, perf


def _lines(capsys):
    return [
        json.loads(line.removeprefix("[perf] "))
        for line in capsys.readouterr().out.splitlines()
        if line.startswith("[perf] ")
    ]


def test_request_correlates_worker_and_response(monkeypatch, capsys):
    monkeypatch.setenv("ODDS_PERF_LOG", "1")
    monkeypatch.setattr(api, "_refresh_quota_snapshot", lambda: None)

    def compute(**kwargs):
        with ThreadPoolExecutor(max_workers=1) as executor:
            perf.submit(executor, perf.emit, "worker", result="hit").result()
        return {"players": []}

    monkeypatch.setattr(api, "compute_projections", compute)
    response = {}
    body = api.application(
        {
            "PATH_INFO": "/projections",
            "QUERY_STRING": "username=secret-user&league_id=private-id&mode=auto",
        },
        lambda status, headers: response.update(status=status, headers=dict(headers)),
    )
    logs = _lines(capsys)
    request_id = response["headers"]["X-Request-ID"]
    assert {log["request_id"] for log in logs} == {request_id}
    assert {log["stage"] for log in logs} == {"worker", "response.serialize", "request"}
    summary = logs[-1]
    assert summary["bytes"] == len(body[0])
    assert summary["status"] == 200
    assert summary["elapsed_ms"] >= 0
    assert "secret-user" not in str(logs) and "private-id" not in str(logs)
    assert response["headers"]["Server-Timing"].startswith("app;dur=")


def test_span_logs_failure_and_resets_context(monkeypatch, capsys):
    monkeypatch.setenv("ODDS_PERF_LOG", "1")
    with perf.request_scope(), pytest.raises(ValueError), perf.span("failed"):
        raise ValueError("secret-url")
    perf.emit("outside")
    logs = _lines(capsys)
    assert len(logs) == 1
    assert logs[0]["outcome"] == "error"
    assert "secret-url" not in str(logs)


def test_disabled_and_health_requests_are_not_traced(monkeypatch, capsys):
    monkeypatch.setenv("ODDS_PERF_LOG", "0")
    monkeypatch.setattr(api, "_refresh_quota_snapshot", lambda: None)
    api.application({"PATH_INFO": "/quota"}, lambda *_: None)
    monkeypatch.setenv("ODDS_PERF_LOG", "1")
    api.application({"PATH_INFO": "/health"}, lambda *_: None)
    assert _lines(capsys) == []
