from __future__ import annotations

import json
import mimetypes
import os
import sys
import threading
import time
import traceback
import urllib.request
from collections.abc import Callable
from pathlib import Path
from socketserver import ThreadingMixIn
from urllib.parse import parse_qs
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

from . import (
    cache_browser,
    defense_advisor,
    live_lineup,
    odds_client,
    odds_details,
    perf,
    ratelimit,
    services,
)
from .build_info import build_info
from .config import DEFAULT_SEASON
from .services import list_defenses, resolve_league, resolve_user_leagues

# Keep these module-level seams stable: API tests and downstream callers patch
# them directly, while their implementation is now live-lineup aware.
compute_projections = live_lineup.compute_projections
compute_best_lineup = live_lineup.compute_best_lineup

_DEBUG_FLAG = False

try:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True, write_through=True)
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(line_buffering=True, write_through=True)
except Exception:
    pass


def _json_response(start_response: Callable, status: str, payload: dict):
    with perf.span("response.serialize"):
        body = json.dumps(payload, indent=2).encode("utf-8")
    headers = [
        ("Content-Type", "application/json; charset=utf-8"),
        ("Content-Length", str(len(body))),
        ("Access-Control-Allow-Origin", "*"),
    ]
    start_response(status, headers)
    return [body]


def _debug_enabled() -> bool:
    return bool(_DEBUG_FLAG) or os.getenv("API_DEBUG") in {"1", "true", "True"}


def set_debug(flag: bool) -> None:
    global _DEBUG_FLAG
    _DEBUG_FLAG = bool(flag)


def _dprint(*args) -> None:
    if _debug_enabled():
        print(*args, flush=True)


@perf.timed("quota.refresh")
def _refresh_quota_snapshot() -> None:
    """Best-effort current quota check; never make app data depend on it."""
    try:
        odds_client.refresh_quota_status()
    except Exception as exc:
        _dprint(f"[api] quota refresh failed: {exc}")


def _attach_quota(payload: dict) -> dict:
    """Return a response with the freshest quota headers observed by this process."""
    result = dict(payload)
    result["ratelimit"] = ratelimit.format_status()
    result["ratelimit_info"] = ratelimit.get_details()
    return result


def _serve_static(start_response: Callable, rel_path: str):
    base = Path(__file__).resolve().parent.parent / "ui"
    target = (base / (rel_path or "index.html")).resolve()
    if base.resolve() not in target.parents and target != base.resolve():
        return _json_response(start_response, "404 Not Found", {"error": "not_found"})
    if not target.is_file():
        return _json_response(start_response, "404 Not Found", {"error": "not_found"})
    content_type, _ = mimetypes.guess_type(str(target))
    content_type = content_type or "application/octet-stream"
    if (
        content_type.startswith("text/")
        or content_type in {"application/javascript", "application/json"}
    ) and "charset" not in content_type:
        content_type = f"{content_type}; charset=utf-8"
    body = target.read_bytes()
    start_response(
        "200 OK",
        [("Content-Type", content_type), ("Content-Length", str(len(body)))],
    )
    return [body]


_PERF_ROUTES = {
    "/projections",
    "/best-lineup",
    "/defenses",
    "/player/odds",
    "/defense-advisor",
    "/quota",
}


def application(environ, start_response):
    path = environ.get("PATH_INFO", "/")
    if path not in _PERF_ROUTES or not perf.enabled():
        return _application(environ, start_response)
    with perf.request_scope() as request_id:
        start = time.perf_counter()
        status_code = 500
        response_size = 0
        query = parse_qs(environ.get("QUERY_STRING", ""))
        mode = query.get("mode", ["auto"])[0]
        week = query.get("week", ["this"])[0]
        if query.get("fresh", ["0"])[0] in {"1", "true", "True"}:
            mode = "fresh"
        mode = mode if mode in {"auto", "cache", "fresh"} else "other"
        week = week if week in {"this", "next"} else "other"

        def timed_response(status, headers):
            nonlocal status_code, response_size
            status_code = int(status.split()[0])
            response_size = int(dict(headers).get("Content-Length", "0"))
            return start_response(
                status,
                [
                    *headers,
                    ("X-Request-ID", request_id),
                    ("Server-Timing", f"app;dur={perf.elapsed_ms(start)}"),
                    ("Access-Control-Expose-Headers", "X-Request-ID, Server-Timing"),
                ],
            )

        try:
            return _application(environ, timed_response)
        finally:
            perf.emit(
                "request",
                route=path,
                week=week,
                mode=mode,
                status=status_code,
                bytes=response_size,
                elapsed_ms=perf.elapsed_ms(start),
            )


def _application(environ, start_response):
    path = environ.get("PATH_INFO", "/")
    query = parse_qs(environ.get("QUERY_STRING", ""))

    def q(name: str, default: str = "") -> str:
        values = query.get(name)
        return values[0] if values else default

    def identity() -> tuple[str | None, int | None]:
        league_id = q("league_id") or None
        roster_raw = q("roster_id")
        try:
            roster_id = int(roster_raw) if roster_raw else None
        except ValueError:
            roster_id = None
        return league_id, roster_id

    def common() -> dict:
        league_id, roster_id = identity()
        mode = q("mode", "auto")
        return {
            "username": q("username", "wesnicol"),
            "season": q("season", DEFAULT_SEASON),
            "week": q("week", "this"),
            "region": q("region", "us"),
            "fresh": q("fresh", "0") in {"1", "true", "True"} or mode == "fresh",
            "cache_mode": mode,
            "league_id": league_id,
            "roster_id": roster_id,
        }

    _dprint(f"[api] GET {path} qs={query}")
    try:
        if path == "/":
            return _serve_static(start_response, "")
        if path == "/settings/cache":
            return _serve_static(start_response, "")
        if path.startswith("/ui/"):
            return _serve_static(start_response, path[len("/ui/") :])
        if path.startswith("/assets/"):
            return _serve_static(start_response, path.lstrip("/"))

        if path == "/debug/odds-cache":
            return _json_response(
                start_response,
                "200 OK",
                cache_browser.cached_odds_rows(q("q")),
            )

        if path == "/debug/cache":
            filename = q("file")
            entry_id = q("entry")
            try:
                if not filename:
                    data = cache_browser.list_cache_files()
                elif entry_id:
                    data = cache_browser.get_cache_entry(filename, entry_id)
                else:
                    data = cache_browser.list_cache_entries(filename)
            except FileNotFoundError:
                return _json_response(
                    start_response,
                    "404 Not Found",
                    {"error": "cache_file_not_found", "file": filename},
                )
            except KeyError:
                return _json_response(
                    start_response,
                    "404 Not Found",
                    {"error": "cache_entry_not_found", "file": filename, "entry": entry_id},
                )
            return _json_response(start_response, "200 OK", data)

        if path == "/health":
            return _json_response(
                start_response,
                "200 OK",
                {
                    "status": "ok",
                    "build": build_info(),
                    "ratelimit": ratelimit.format_status(),
                    "ratelimit_info": ratelimit.get_details(),
                },
            )

        if path == "/quota":
            _refresh_quota_snapshot()
            return _json_response(start_response, "200 OK", _attach_quota({"status": "ok"}))

        if path == "/user/leagues":
            username = q("username")
            if not username:
                return _json_response(
                    start_response, "400 Bad Request", {"error": "username_required"}
                )
            data = resolve_user_leagues(username, q("season", DEFAULT_SEASON))
            status = "404 Not Found" if data.get("error") else "200 OK"
            return _json_response(start_response, status, data)

        if path == "/league/resolve":
            league_id = q("league_id")
            if not league_id:
                return _json_response(
                    start_response, "400 Bad Request", {"error": "league_id_required"}
                )
            data = resolve_league(league_id)
            status = "404 Not Found" if data.get("error") else "200 OK"
            return _json_response(start_response, status, data)

        if path == "/projections":
            _refresh_quota_snapshot()
            data = compute_projections(**common())
            return _json_response(start_response, "200 OK", _attach_quota(data))

        if path == "/defenses":
            _refresh_quota_snapshot()
            data = list_defenses(**common())
            return _json_response(start_response, "200 OK", _attach_quota(data))

        if path == "/defense-advisor":
            params = common()
            if params["cache_mode"] not in {"auto", "cache", "fresh"}:
                return _json_response(
                    start_response, "400 Bad Request", {"error": "invalid_odds_data_mode"}
                )
            data = defense_advisor.list_defense_advisor(**params)
            return _json_response(start_response, "200 OK", _attach_quota(data))

        if path == "/best-lineup":
            params = common()
            params["target"] = q("target", "mid")
            if params["target"] not in {"floor", "mid", "ceiling"}:
                return _json_response(
                    start_response,
                    "400 Bad Request",
                    {"error": "target_must_be_floor_mid_or_ceiling"},
                )
            _refresh_quota_snapshot()
            data = compute_best_lineup(**params)
            return _json_response(start_response, "200 OK", _attach_quota(data))

        if path == "/player/search":
            return _json_response(
                start_response,
                "200 OK",
                services.search_players(q("q")),
            )

        if path == "/player/odds":
            params = common()
            params["name"] = q("name")
            params["player_id"] = q("player_id") or None
            _refresh_quota_snapshot()
            data = odds_details.get_player_odds_details(**params)
            return _json_response(start_response, "200 OK", _attach_quota(data))

        return _json_response(start_response, "404 Not Found", {"error": "not_found", "path": path})
    except Exception as exc:
        if _debug_enabled():
            traceback.print_exc()
        else:
            print(f"[api] error: {exc}")
        return _json_response(
            start_response,
            "500 Internal Server Error",
            {"error": str(exc), "ratelimit": ratelimit.format_status()},
        )


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Odds Fantasy API")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args()

    set_debug(args.debug)
    if args.debug:
        os.environ["API_DEBUG"] = "1"

    class ThreadingWSGIServer(ThreadingMixIn, WSGIServer):
        daemon_threads = True
        allow_reuse_address = True

    class DebugRequestHandler(WSGIRequestHandler):
        def log_message(self, format, *args):
            if _debug_enabled():
                super().log_message(format, *args)

    with make_server(
        args.host,
        args.port,
        application,
        server_class=ThreadingWSGIServer,
        handler_class=DebugRequestHandler,
    ) as httpd:
        print(f"[api] Serving on http://{args.host}:{args.port}", flush=True)

        def probe_ready():
            url = f"http://{args.host}:{args.port}/health"
            for _ in range(30):
                try:
                    with urllib.request.urlopen(url, timeout=2) as response:
                        if getattr(response, "status", 200) == 200:
                            print(f"[api] READY on http://{args.host}:{args.port}", flush=True)
                            return
                except Exception:
                    time.sleep(0.2)
            print(f"[api] READY on http://{args.host}:{args.port} (health pending)", flush=True)

        threading.Thread(target=probe_ready, daemon=True).start()
        httpd.serve_forever()


if __name__ == "__main__":
    main()
