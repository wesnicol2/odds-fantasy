# Odds Fantasy

Odds Fantasy turns sportsbook markets into fantasy-football decision support for a selected Sleeper roster.

The app has four focused destinations:

- **Dashboard** — the default decision-first command center: the closest start/sit calls worth checking, this week's ideal Mid lineup before kickoff or best remaining lineup after games begin, and the best available/owned defenses for this week and next week.
- **Players** — a linked analytical workstation with roster ranking, Floor / Mid / Ceiling, probability curves, position/player filters, Target FP analysis and sportsbook evidence.
- **Defenses** — every NFL defense ranked by its opponent's implied team total, with league ownership shown; the **Playoff advisor** compares Weeks 16 and 17 together.
- **Lineup** — optimize your modeled starters for Floor, Mid, or Ceiling while respecting already-locked games.

Dashboard intentionally summarizes conclusions rather than recreating projection logic. Its lineup and bench-pressure values come from the same backend optimizer used by Lineup, and its defense shortlists reuse the same ranked defense payload used by Defenses.

## What the player numbers mean

The projection engine reconstructs a distribution for each priced stat from bookmaker lines, applies the league's real Sleeper scoring rules, samples those stat distributions, and sums them into one fantasy-points distribution. **Kicker is the explicit exception:** its Floor / Mid / Ceiling come directly from the sportsbook `player_kicking_points` distribution (3 per made field goal, 1 per made extra point), because the available market does not reveal field-goal distance or miss outcomes well enough to reproduce every Sleeper kicker scoring rule honestly.

- **Floor** — 10th percentile modeled points
- **Mid** — 50th percentile modeled points
- **Ceiling** — 90th percentile modeled points

For QB/RB/WR/TE these are fantasy points under the selected league's scoring. For K they are sportsbook kicking points used as a clearly labeled comparison proxy; distance bonuses, per-yard field-goal scoring and miss penalties are not included. A lineup containing K therefore has a **modeled score**, not an exact Sleeper team-score forecast.

The browser does not create a second projection model. The fantasy-points chart converts the dense backend-supplied survival curve into one-point probability-mass buckets, so the x-axis is the fantasy score and the y-axis is the chance of landing in the one-point bucket centered on that score. The chart focuses on the central 99% of each compared player's mass so extreme low-probability tails do not compress the useful shape. Setting **Target FP** still derives `P(FP ≥ target)` from the backend-supplied fantasy-points curve and ranks the visible players by that probability. For K, that same interaction operates on the labeled kicking-points proxy rather than league-adjusted fantasy points.

Individual-stat charts re-express the same backend-fitted sportsbook distributions according to the metric's support. Yardage uses a continuous probability-density view (`x = value`, `y = P(x)`) sampled densely from the canonical fitted distribution and kernel-smoothed for display so sparse sportsbook thresholds do not create artificial spikes or zero-probability holes. High-granularity integer stats such as receptions and kicking points use exact probability mass at each integer (`P(X = x)`) with visible points and a smoothed connecting line. Low-granularity counts such as passing TDs, anytime TDs and interceptions use one vertical threshold gauge per value, with each player's marker showing `P(X ≥ x)`.

Compared player series stay at full color and opacity even when another player is selected or hovered. Selection is indicated with a modestly heavier stroke and higher draw order instead of dimming the other players, so every compared curve remains readable.

Continuous and high-granularity charts support axis-specific rescaling. On touch devices, pinch directly on the x-axis or y-axis to zoom only that axis while the chart updates continuously. Mouse-wheel or trackpad scrolling over an axis provides the same behavior on desktop; when an axis control is keyboard-focused, `+` and `-` zoom and `0` resets that axis.

Sportsbook evidence stays mathematically consistent with those views. Exact source-book thresholds can be marked on the x-axis of `P(x)` charts, while de-vigged consensus anchors remain inspectable in **Explain betting lines** because they are cumulative `P(X ≥ x)` quantities and therefore do not share the density/PMF y-axis. Low-granularity gauges already use the same cumulative threshold semantics directly.

Core markets are used to measure line completeness, not to decide whether a player may be considered. If at least one supported market is usable, Odds Fantasy builds a partial-evidence Floor/Mid/Ceiling distribution from the lines that exist and keeps that player in graphs, lineup optimization and start/sit comparisons. Missing markets remain named as **limited line coverage** so the projection is not mistaken for a complete one. If a player has zero usable markets, their projection stays unknown rather than becoming 0 FP, but an actionable non-starter still appears in Dashboard's small **Coverage watch**. A failed sportsbook/provider request remains distinct from genuine missing coverage: it is shown as an odds-source error, not as proof that the market does not exist, and any surviving source evidence remains inspectable.

The header quota readout is refreshed independently of the odds cache. It uses The Odds API's zero-credit sports endpoint to obtain current remaining/used headers, throttled to one provider check per minute. In Auto mode, the stable NFL event list keeps the historical 12-hour cache by default, while event player-prop payloads use a separate `PLAYER_ODDS_TTL` with a 15-minute default so an early incomplete slate does not remain authoritative for half a day.

## Using the app

1. On a fresh browser, enter your Sleeper username. If Sleeper returns one league and identifies your owned roster, setup goes straight to the dashboard. If you have multiple leagues, choose the league; a manual team chooser appears only when roster ownership is ambiguous. The final selection is saved in browser cookies.
2. Start on **Dashboard** for the current decision. The closest optimizer-paired start/sit calls appear first; select one to open the detailed weekly comparison. Before any game starts the supporting lineup section shows the ideal lineup. Once a submitted starter's game has begun, that player is fixed in the submitted slot at their current Sleeper fantasy points and Dashboard becomes **Best remaining lineup**. Players whose games already began on your bench are no longer eligible for recommendations.
3. Use **Players**, **Defenses**, or **Lineup** when you want to drill down. Those destinations have their own **This week / Next week** context selector; Dashboard intentionally spans both defense weeks itself.
4. In **Players**, use position filters and graph checkboxes to choose comparisons. Select a player to keep its projection/evidence in the inspector. The inspector immediately lists every normalized book/source for that player; expand a source to see every main/alternate market line and over/under price it contributed. Already-started players remain inspectable but are marked `LOCKED` and sorted behind players whose decisions are still actionable. The fantasy-points inspector breaks the player's mean into exact per-stat expected-point contributions; select any contribution to open that stat's distribution and betting-line evidence. K appears as a normal position filter but carries the kicker-proxy disclosure wherever its modeled range is shown.
5. Enter or drag **Target FP** to compare each visible player's chance of reaching a specific fantasy score. Use **Explain betting lines** when you want the consensus anchors and source sportsbook prices. For K, Target uses the sportsbook kicking-points distribution rather than distance-aware Sleeper scoring.
6. In **Defenses**, lower opponent implied total ranks higher. The table marks a defense as Available, Yours, or Taken. Select any number — implied total, Floor, Mid, Ceiling or the book count — to open that team's detail panel showing exactly how the number was calculated: the per-sportsbook totals and spreads behind the implied total, or the points-allowed bracket and league scoring behind the range.
7. In **Lineup**, choose Floor, Mid, or Ceiling. If games have started, the objective applies only to slots you can still change; locked starters contribute actual points and stay in their submitted slots. K is an eligible starter slot when a complete kicking-points market exists; otherwise the slot is reported as unfilled rather than assigned 0.

Primary navigation preserves the analytical workspace in memory instead of rebuilding it as a set of disconnected pages. Browser Back/Forward restores the destination and week context. On desktop the primary navigation is a compact horizontal strip; on narrow screens it becomes a persistent bottom navigation bar so the Players visualization keeps its horizontal space.

Dashboard shows the **direct points gap to the starter a bench player would actually replace**, rather than the loss to the entire lineup. Start/sit comparisons appear beneath that displaced starter even if other players shift between FLEX and dedicated positions. Among equally optimal assignments, higher-projected RBs, WRs and TEs take their native position slots before FLEX; any already-started players remain fixed in their submitted slots. After kickoff, started bench players cannot be recommended. For K, the corresponding gap is labeled as modeled points because the kicker component is the market proxy. Selecting that row opens this week's tie-breaker matrix with the displaced starter: aligned projection ranges, game spread/total and team implied total, per-stat expected-point contributions, and one-click stat distribution drill-downs. The matrix measures the week twice — once in league fantasy points and once in raw stat value — and deliberately excludes ADP, season-long rank, rest-of-season schedule and every other draft or multi-week input.

In **Players**, choose **Compare two players** to open a manual comparison. Clicking either player's name (in the heading or matrix header) opens a searchable replacement picker. Type at least two characters to search the cached Sleeper directory beyond your roster; selecting a player fetches that player's weekly sportsbook evidence and projection on demand. Only the two chosen players are graphed. Manual comparisons show the median difference but never claim to be an optimizer-selected start/sit decision. Dashboard-started comparisons retain their optimizer recommendation until either player is replaced. Players without usable lines display an unavailable projection rather than zero. Search itself consumes no Odds API quota; selecting an outside-roster player may require new on-demand sportsbook markets. Kicker comparisons are the documented exception to the league-fantasy-points wording: their projection rows are based on sportsbook kicking points.

The lock boundary is kickoff. Sleeper's submitted starter order supplies the actual fantasy slots and Sleeper matchup scoring supplies current fantasy points. Sleeper's `in_game` and `complete` schedule statuses lock games even when the schedule has a date but no kickoff time or the odds event has disappeared; known kickoff times handle upcoming games. The schedule status cache refreshes every minute. In Players, an already-started player shows actual Sleeper FP in place of a stale model range, and is no longer graphed as a future projection. A missing Sleeper score remains unknown rather than being displayed as zero; lineup totals are withheld until every locked starter's score is available. The UI says `LOCKED`, not `LIVE` or `FINAL`, because kickoff proves the fantasy decision is closed, not that the NFL game is finished.

**Settings** contains operational odds-data controls: Auto (cached), Cache only, and Force fresh. Changing modes changes subsequent API requests and does not change projection mathematics.

When a main Dashboard, Players, Defenses, or Lineup odds request takes longer than a brief cache hit, a centered progress dialog blocks other app actions until loading completes. The animated bar is intentionally indeterminate because the server does not expose a reliable percentage; Dashboard also counts how many of its three sections are ready. **Cancel** stops waiting for the active browser requests, closes the dialog, and leaves already-loaded results intact; **Retry** starts a new attempt. A request already accepted by the server may continue processing after browser cancellation. Background player evidence preloads do not block navigation.

Kickers are modeled from `player_kicking_points` plus its alternate ladder when available. The market is useful for ranking and start/sit comparison because it directly prices made-kick scoring, but it is intentionally **not** converted into exact Sleeper fantasy points: field-goal distance bonuses/per-yard scoring and miss penalties are unknowable from that market. Missing kicker lines remain unknown and leave K unfilled rather than creating a zero score.

### Playoff defense advisor

Open **Defenses → Playoff advisor** for a combined Week 16–17 DST shortlist.
Unlike the weekly defense table, its order is based on recent opponent form,
two-week matchup consistency, documented QB/OL/coaching context and lineup
conflicts. The advisor includes defenses owned by other managers so you can
monitor potential drops; ownership and market implied points are context, not
ranking inputs. Refresh the view daily during playoff preparation.

Recent team scoring is a proxy for offensive form (it includes non-offensive
scores). Future starters and injury returns are uncertain; missing evidence
and unavailable odds are displayed as unknown rather than assumed favorable.
The ranking is a heuristic, not a fantasy-points projection or a guarantee of
either week's result. Automated waiver actions and AI news synthesis are not
included.

Defense Floor/Mid/Ceiling used by Lineup is intentionally partial: it prices the points-allowed component from the opponent implied total. Sacks, turnovers and defensive touchdowns are not modeled.

## Running locally

For frontend development, run the API and Vite development server separately:

```bash
pip install -r requirements.txt
pip install -e ".[dev]"
python -m oddsfantasy.api --host 127.0.0.1 --port 8000
```

In another shell:

```bash
cd frontend
npm ci
npm run dev
```

Open `http://localhost:5173`. Vite proxies application API routes to port 8000.

For the production-shaped runtime, build and run Docker; the image builds the React app and the Python service serves the compiled assets from port 8000:

```bash
docker build -t odds-fantasy .
docker run --rm -p 8000:8000 odds-fantasy
```

After modifying Python, normalize it with the repo-owned pinned tool instead of hand-formatting:

```bash
./scripts/fix
```

Before every push, run the same Python verification gate CI runs:

```bash
./scripts/verify
cd frontend
npm ci --no-audit --no-fund
npm run check
npm run typecheck
npm run build
```

Feature/main CI additionally builds the exact Docker image and runs Chromium against the production-served React application with deterministic mocked application-data APIs. The deployed home-server Test container is optional and is reserved for deployment-specific verification. When the running image is tagged `test`, the UI always shows a fixed build stamp with the deployed commit ID and the commit's own UTC Git timestamp as **Updated**. `GET /health` also retains the later image build timestamp separately for deployment diagnostics.

## Endpoints

- `GET /health`
- `GET /quota`
- `GET /user/leagues?username=&season=`
- `GET /league/resolve?league_id=`
- `GET /projections?league_id=&roster_id=&week=this|next&mode=auto|cache|fresh`
- `GET /player/search?q=` (cached Sleeper directory; no sportsbook call)
- `GET /player/odds?league_id=&roster_id=&week=this|next&name=&player_id=&mode=auto|cache|fresh` (`player_id` optional for outside-roster drill-down)
- `GET /defenses?league_id=&roster_id=&week=this|next&mode=auto|cache|fresh`
- `GET /defense-advisor?league_id=&roster_id=&mode=auto|cache|fresh` — Week 16–17 combined defense ranking
- `GET /best-lineup?league_id=&roster_id=&week=this|next&target=floor|mid|ceiling&mode=auto|cache|fresh`

## Project structure

- `frontend/` — React + TypeScript analytical workstation; Vite builds the production assets.
- `oddsfantasy/api.py` — WSGI API and compiled-static-file server.
- `oddsfantasy/services.py` — cached application data flows.
- `oddsfantasy/live_lineup.py` — current-week Sleeper matchup state and the kickoff lock boundary used to freeze already-made lineup decisions.
- `oddsfantasy/planner.py` — maps roster players to games and needed prop markets.
- `oddsfantasy/aggregator.py` — normalizes raw per-book market data.
- `oddsfantasy/market_math.py` — de-vigging and stat-distribution reconstruction.
- `oddsfantasy/projection.py` — canonical player sampling/curve, including the explicit K kicking-points proxy.
- `oddsfantasy/graph_data.py` — display-only density, PMF and threshold-gauge data from canonical fitted stat distributions.
- `oddsfantasy/scoring.py` — Sleeper scoring-rule translation for league-scored player markets.
- `oddsfantasy/odds_details.py` — source-line player drill-down and stat graph payloads.
- `oddsfantasy/defense.py` — implied-team-total and points-allowed DEF math.
- `oddsfantasy/lineup.py` — pure starter-slot optimizer and optimizer-derived bench-pressure calculation.
- `scripts/` — repo-owned Python fix and verification commands used locally and by CI.
- `tests/` — unit/integration tests plus the production-container browser smoke script.

The repository does not keep a second hand-written production UI. Docker builds `frontend/` and copies the Vite output into the Python runtime's static directory.

## Deployment

See `CONTRIBUTING.md`. Changes move strictly `dev/*` → `feature/*` → `main`.

### Diagnosing slow odds loading

Odds data endpoints emit request-correlated JSON lines prefixed with `[perf]` by
default (`ODDS_PERF_LOG=0` disables them). They include total server latency,
HTTP status, response bytes, week/mode, cache outcomes, provider/network timing,
disk writes and lock waits, Sleeper calls, quota refresh, projection/curve
generation, lineup optimization and JSON serialization. No full URLs, API keys,
league IDs, or player names are included in these diagnostic lines.

After the test image is running, reproduce a slow load in Auto mode, repeat
immediately for a warm-cache comparison, and optionally test Cache mode.
Avoid Fresh unless deliberately testing a provider refresh; it can spend quota.

```sh
docker logs --since 15m odds-fantasy-test 2>&1 | grep '\[perf\]'
```

Filter by the `request_id` from a slow `stage=request` line to compare stages.
The browser console also reports the same request ID, time to response headers,
body transfer/JSON parsing, and server timing. These timings overlap when work
runs concurrently; don't add child spans together to calculate request latency.
Browser logs measure HTTP time, not React rendering or time spent on browser
cache hits. The diagnostics neither change cache policy nor make extra provider
requests.
