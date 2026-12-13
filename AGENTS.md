# Odds Fantasy — implementation notes

`README.md` explains use, `CONTRIBUTING.md` owns process,
`docs/fantasy-projection-methodology.md` is the mathematical contract, and
`docs/design.md` is the UI/visualization contract.
`docs/defense-advisor.md` specifies the playoff DST advisor.

## Product boundary

The application has four primary destinations:

1. **Dashboard** — the default low-noise command center. Before kickoff it synthesizes this week's ideal Mid lineup; after games begin it becomes the best remaining lineup, with started decisions frozen, plus optimizer-derived bench pressure and the best available/owned defenses for this week and next week.
2. **Players** — one linked analytical workstation: roster ranking, Floor / Mid / Ceiling, fantasy/stat probability visualizations, position/player comparison filters, Target FP and a persistent evidence inspector.
3. **Defenses** — all NFL defenses sorted by opponent implied team total, with Sleeper league ownership; a separate Playoff advisor evaluates Weeks 16 and 17 together.
4. **Lineup** — maximize Floor, Mid, or Ceiling across the league's actual modeled starter slots while respecting decisions already locked by kickoff.

Live scoring uses Sleeper's current-week matchups and per-game schedule status. The schedule is cached briefly (60s), not for a full season, since date-only records transition from `pre_game` to `in_game` to `complete`. Explicit started statuses take precedence over any stale scheduled kickoff. Missing matchup points are not fabricated as 0: the optimizer freezes the slot, but its total remains unknown until Sleeper provides scoring. Already-started players show actuals rather than pregame distributions in the Players workspace; the lineup optimizer still uses the selected target for unstarted slots.

Dashboard is synthesis, not a second analytical engine. It consumes the same backend optimizer and defense ranking used by the detailed Lineup and Defenses destinations. Player evidence remains progressive disclosure inside the Players workstation. There is no separate Graphs product surface and no alternate browser-side projection engine.

Main-view fetches (Dashboard, Players, Defenses, Lineup) share a cancellable, single-owner loading session in `App.tsx` and an accessible native modal dialog. The modal appears only after a 250ms delay to avoid flicker for cache hits. Its bar stays indeterminate rather than fabricating completion from a network request, while Dashboard may show genuinely completed sections. Every session passes its `AbortController` signal to the existing browser API and is token-guarded so stale requests cannot dismiss new sessions. Cancel aborts the browser requests, clears the matching loading state, preserves existing responses, and offers Retry; server-side processing may not stop. Passive player-detail preloads remain nonblocking.

The product-level simplicity rule is **decision first, detail on demand**. Default surfaces should contain only information needed for the next decision; raw evidence, additional metrics and configuration belong one level deeper. Prefer selection/reveal over adding permanent cards or controls.

Pre-draft boards, model-comparison tools, book-coverage dashboards and alternate client-side projection engines remain removed.

## Frontend architecture

`frontend/` is the only authored frontend source for the analytical workstation specified in `docs/design.md`.

The stack is deliberately small:

- **React 19 + TypeScript** own components and interaction logic.
- **Vite 8** owns development and production bundling.
- **Apache ECharts 6** renders analytical visualizations.
- **Zustand** owns the small shared workstation state that coordinates destination, week, ranking, chart, filters and inspector.
- **Biome** is the whole JavaScript/TypeScript/CSS formatting and linting story. Do not add ESLint or Prettier unless an explicit owner decision changes that contract.

React was chosen over Astro because the target UI is one coordinated interactive application rather than a mostly-static page with isolated interactive islands. Ranking selection, chart emphasis, metric/position filters, selected player and Target FP intentionally update one another continuously. Svelte was viable, but React was preferred for its mature ecosystem, predictable ECharts integration and broad agent familiarity.

State ownership is strict:

- Zustand owns canonical browser interaction state such as destination, week, metric, selected player(s), position filters, Target threshold, data mode and lineup objective.
- The URL stores only meaningful navigation context. The app uses root query parameters (`view=players|defenses|lineup` and `week=this|next`) rather than adding a routing dependency; Dashboard is the clean root URL. Browser Back/Forward synchronizes those parameters back into Zustand.
- Dashboard deliberately has no global week toggle because its defense plan spans both this and next week. Players, Defenses and Lineup treat week as page context rather than separate destinations.
- React components consume shared state and API data.
- ECharts receives data/options as a renderer and emits interaction events back to the application. It must not become the canonical owner of application state.
- The Python backend remains canonical for projections, probability distributions, scoring, lineup eligibility and sportsbook modeling. Browser code may derive display-only quantities from canonical payloads (for example `P(FP >= target)` from the supplied fantasy-point curve) but must not refit sportsbook evidence or create a second projection/lineup model.

Primary navigation is a compact horizontal strip on desktop and a persistent bottom bar on narrow screens so navigation does not consume the width needed by the Players visualization. Navigation keeps the React application mounted; switching destinations must not unnecessarily clear comparison/filter state or trigger provider work unrelated to the destination being opened.

Keep component boundaries recognizable: application shell/navigation, dashboard, ranking pane, probability chart, Target control, inspector/evidence, league setup/settings, defense view and lineup view. Prefer focused components/state selectors over rebuilding a monolithic application component.

## Production frontend runtime

The Dockerfile is the production frontend build contract:

1. a Node 22 build stage runs `npm ci` and `npm run build` in `frontend/`;
2. the Python runtime copies the Vite `dist/` output into `/app/ui/`;
3. `oddsfantasy.api` serves `/app/ui/index.html` at `/` and compiled assets from the same directory.

The repository intentionally does **not** keep a second hand-written `ui/` implementation. Treat `/app/ui/` as generated runtime output. Do not add source files under repository `ui/` as a fallback or bypass the Vite build.

Published images carry `APP_COMMIT`, `APP_IMAGE_TAG`, `APP_COMMIT_AT`, and `APP_BUILT_AT`; `GET /health` is the runtime source of truth for that metadata. `commit_at` is the Git committer timestamp for the deployed commit, while `built_at` is when CI built the container image. When `image_tag` is `test`, React must keep a visible, fixed build stamp on every screen showing the short commit ID and `commit_at` as the UTC **Updated** time. Never label the image build time as the app update time. Do not derive either value from browser build-time constants or hide this stamp in Settings.

For local UI development, run the Python API on port 8000 and Vite on port 5173; `frontend/vite.config.ts` proxies application API routes to the Python service.

## League identity and operational data mode

`league_id` + `roster_id` browser cookies are authoritative after setup. Username is primarily league discovery and a legacy API fallback.

A fresh browser must be able to complete username → league → team setup entirely in React. Opening **Change league** for an existing identity must not delete the active selection until a replacement team is committed.

Odds data mode is operational state, not model state:

- `auto` reuses provider caches normally;
- `cache` forbids provider refreshes;
- `fresh` bypasses reusable odds caches for newly loaded data.

Client-side response caches must include identity and data mode in their keys so responses from one team or mode cannot silently satisfy another.

## One player projection engine

`oddsfantasy.projection.project_player` is the only player projection engine.

Pipeline:

`Sleeper roster → planner → Odds API → aggregator → market_math → scoring → projection`

`market_math.py` converts/de-vigs prices, takes consensus across books, enforces monotonic survival probabilities and reconstructs stat distributions. `projection.py` samples each modeled stat, scores each draw with Sleeper rules, sums fantasy points and reads 10th/50th/90th percentiles.

Cross-stat correlation is still assumed independent because the market feed does not provide a joint distribution.

## Visualizations are presentation-only canonical data

`PlayerProjection.samples` is the source of truth for the fantasy-points distribution. `survival_curve()` downsamples the same samples used for Floor/Mid/Ceiling into `P(FP >= x)` points. The browser converts that supplied curve into the existing one-point fantasy-score probability-mass display; Target FP continues to interpolate the canonical survival curve.

For individual stats, `oddsfantasy.graph_data.distribution_graph()` reads the already-fitted `StatProjection.distribution` and chooses one of three display projections without refitting anything:

- **continuous density** — yardage-like metrics are displayed as `x = value`, `y = P(x)` using a dense, display-only density derived from the fitted distribution across its central range;
- **discrete PMF** — high-granularity count metrics such as receptions expose exact `P(X = x)` at integer values; the frontend may visually smooth the connecting line, but the displayed point values remain the backend PMF;
- **threshold gauge** — low-granularity count metrics such as passing TDs, anytime TDs and interceptions expose `P(X >= x)` for each useful integer threshold.

`graph_data` is display-only. It must never refit sportsbook lines or participate in projection sampling, fantasy scoring, percentiles, means or distribution fitting. The same rule applies to `StatProbabilityChart`: ECharts/CSS map backend values to pixels and interaction affordances; they do not create a probability model.

`/player/odds` includes graph points alongside de-vigged consensus anchors and exact source sportsbook lines. Their units matter:

- exact sportsbook line locations are x-axis evidence and may be marked on continuous-density or PMF charts;
- consensus anchors are cumulative `P(X >= x)` evidence, so they remain in the inspector when the active chart's y-axis is density or PMF rather than being plotted at incompatible y-values;
- low-granularity gauges already use cumulative threshold semantics, so their player marker height directly represents `P(X >= threshold)`.

`Explain betting lines` expands the same payload into consensus probabilities plus raw book/line/over/under prices. Evidence remains linked to the selected player without introducing a second representation of the fitted distribution.

Target FP is also display-only. The browser interpolates the supplied fantasy-point survival curve to show/rank `P(FP >= target)`; changing Target FP must not make a provider request or modify Floor / Mid / Ceiling.

The selected player's fantasy-point inspector presents `StatProjection.expected_points` as an additive mean-point breakdown. The browser may order and scale those values for display and use a contribution row to select the corresponding stat metric, but it must not estimate contributions from chart geometry. The breakdown applies to the mean because expected values are additive; it must not imply that independently computed per-stat quantiles add up to the player's Floor, Mid or Ceiling.

## Shared player week context

`services._load_week_context()` caches the expensive roster/player-prop path for `(identity, week, region, data mode)`:

1. resolve Sleeper roster/scoring;
2. fetch the NFL event list once;
3. plan the roster's needed markets from that same event list;
4. fetch each relevant game concurrently once;
5. normalize raw book lines;
6. cache for `SERVICE_CACHE_TTL`.

Data mode is part of the key so a cache-only partial/miss cannot satisfy a later Auto request during the short service TTL. The provider-level caches have different freshness horizons: the stable NFL event list uses `ODDS_TTL` (12 hours by default), while event player-prop payloads use `PLAYER_ODDS_TTL` (15 minutes by default). The latter prevents an early-week incomplete prop response from remaining authoritative through a much later market state.

The report, lineup and player-evidence requests consume that same context, so evidence loading normally adds no fresh Odds API calls and cannot silently use different lines from the ranking row. Failed per-game sportsbook fetches are retained in the same context as structured diagnostics instead of being dropped as empty evidence. Player rows/details map warning/error diagnostics back to the affected game/player so the UI can distinguish a transport/source failure from a successful fetch that simply contained no matching lines. Stat metric comparison may request details for multiple selected players, but those HTTP requests reuse the shared backend week context.

## Missing coverage semantics

Line coverage is diagnostic context, not an eligibility gate. The normal core-market set remains useful for measuring completeness:

- QB: passing yards, passing TDs, interceptions, rushing yards.
- RB: rushing yards, receiving yards, anytime TD.
- WR/TE: receiving yards, anytime TD.
- RB/WR/TE also expect receptions when the league awards reception points.
- K expects kicking points.

Peripheral markets such as WR/TE rushing yards remain optional. Alternate lines improve a market's reconstruction but are not independently required when the base market can already be modeled.

If at least one supported market produces a usable `StatProjection`, `PlayerProjection.has_projection` is true and the player receives Floor/Mid/Ceiling/mean plus a fantasy-point curve from the evidence that actually exists. Missing core markets set `coverage_status=partial` and remain explicit in `missing_markets`, but they do not remove the player from graphs, lineup optimization, bench pressure, or start/sit comparisons. Do not impute a missing market as an observed zero; the returned projection is explicitly a partial-evidence projection and may understate or otherwise distort the full fantasy distribution.

If zero supported markets can be modeled, `has_projection` remains false, Floor/Mid/Ceiling/mean stay null at the service boundary, and the player is still carried into Lineup's `coverage_watch` when they are a still-actionable non-starter. This keeps the player visible without fabricating 0 FP. Dashboard renders incomplete non-starter coverage as a visually secondary warning beneath/inside the stronger FP-back close-call treatment.

A failed fetch must never be rendered as proof that no market exists. It remains an operational `data_status`/`data_issues` warning, and `/player/odds` keeps all surviving source evidence grouped under `books`.

## Defense comparison

Defense ranking is intentionally separate from the player-prop model.

`services.list_defenses()`:

- resolves the requested this/next-week window;
- fetches only `spreads,totals`, once per game and concurrently;
- derives each opponent's implied team total independently per book;
- takes the median implied total across books;
- returns all 32 defenses, with BYE teams at the bottom;
- joins Sleeper rosters to mark Available / Yours / Taken.

`defense.py` owns the pure math. Lower opponent implied total is the ranking signal.

Dashboard does not rerank defenses in the browser. It keeps the server order, removes defenses owned by another fantasy team, removes non-playable rows, and shows only the first few Available/Yours rows for each week. The full evidence/ranking remains in Defenses.

Lineup also needs a DEF Floor/Mid/Ceiling value. That range uses only Sleeper's points-allowed scoring brackets, with a Normal team-score uncertainty around the market implied total. It does **not** estimate sacks, interceptions, fumble recoveries or defensive touchdowns. Keep that limitation explicit.

## Playoff defense advisor

The playoff advisor is separate from the weekly defense comparison and does not
change the existing defense math used by Dashboard or Lineup. The backend owns
the two-week ranking and evidence; the browser displays its order and
week-specific signals, ownership, lineup conflicts and supplementary lines.
Do not infer a future injury recovery, starter, coaching change or a missing
market. The advisor uses completed games only for form and season context;
market and season context do not rank defenses. It never triggers a player-prop
refresh to guess future lineup conflicts. See `docs/defense-advisor.md`.

## Best lineup and bench pressure

`lineup.py` is pure and has no network knowledge. It accepts already-projected players, the selected roster's owned defenses, Sleeper `roster_positions`, and optional lock constraints supplied by `live_lineup.py`.

A memoized assignment search maximizes the requested target across eligible starter slots. It supports QB/RB/WR/TE/DEF plus FLEX, WRRB_FLEX, REC_FLEX and SUPER_FLEX. Bench/IR/TAXI slots are ignored. After each optimization, canonicalize only the movable same-position assignments: strongest RB/WR/TE (and other native-position players) first fill their dedicated slots ahead of FLEX-family slots. Preserve locked slots, selected players, and total.

For the current week, `live_lineup.py` is the actionability boundary. It reads the selected Sleeper matchup's ordered submitted `starters` plus per-player fantasy points, then compares each roster player's NFL team against the game commence times already present in the shared week plan. Once kickoff has passed:

- a submitted starter is an immutable constraint in that exact slot;
- its actual Sleeper fantasy points replace its projection in the lineup objective;
- a player who was on the bench is removed from every candidate/bench-pressure solution;
- the remaining target (Floor/Mid/Ceiling) applies only to slots whose games have not begun.

Do not infer this state in React. The browser renders `locked`, `actual_points`, `locked_count`, `remaining_projected_points`, and `decisions_remaining` from the backend. Use the word **LOCKED** rather than LIVE/FINAL unless a future source explicitly supplies NFL game status; kickoff proves the fantasy decision is closed but does not prove the game is final.

The live-state lookup is best effort. If Sleeper matchup state cannot be fetched, projections still render rather than taking down the app. It must not consume extra Odds API player-prop calls; it reuses the commence times already loaded for the week.

The optimizer also returns `bench_pressure`. For each actionable bench player, it forces that player into a valid movable slot and reoptimizes. `delta_to_lineup` retains the full-lineup opportunity cost. `direct_fp_gap` and `displaced_points` are calculated by comparing the forced candidate with the **actual baseline starter removed** from the optimal lineup, including across FLEX reshuffles. Dashboard and start/sit inspector display that direct gap under the displaced starter's slot. Keep both metrics separate, and never recompute eligibility or point gaps in React. Locked starters never move.

Selecting a Dashboard bench-pressure row carries the exact bench player/displaced starter pair and `direct_fp_gap` into Players as start/sit comparison context. The browser narrows the existing comparison series to those two players and loads both canonical `/player/odds` payloads from the shared week context. The inspector presents a weekly tie-breaker matrix: projection ranges, same-week game lines, `StatProjection.expected_points` aligned by market, and the same markets measured again in raw stat value from `StatProjection.stat_range`. Selecting either row changes the shared metric so the central chart compares the two backend-supplied stat distributions. Floor/mid/ceiling is drawn with the shared `RangeThermometer` glyph on a zero-anchored scale shared by the row's two players; the glyph maps supplied percentiles to CSS offsets and must not compute a percentile of its own. Fantasy-point and stat-value row wins are tallied separately because a stat and the points it produces are one market, and stat-value direction follows the sign of the modeled contribution rather than assuming a larger stat is better. When a running back is compared with a wide receiver or tight end, rushing and receiving yardage collapse into one `rush_reception_yds` row: the contribution is the summed `StatProjection.expected_points`, and the range comes from `projection.combined_stat_range`, which samples the component distributions because percentiles are not additive. `/player/odds` carries it as `combined_markets`. Every other pairing, and every other market, stays per-market. While a comparison is open the Players workspace stacks in decision order — matrix, then chart, then ranking — by reordering the keyed pane elements themselves so tab order follows the layout, not by CSS `order` alone. It must not show ADP, draft rank, season win totals, rest-of-season projections, multi-week SOS or any input outside the requested week. The lineup recommendation remains optimizer-derived; the browser may count higher comparable rows only as a display aid and must not pretend those correlated rows are independent evidence or a confidence score.

Manual comparisons begin from the Players ranking button and maintain exactly two compared series. Either name in the comparison title or matrix heading opens the search picker. An untyped picker shows roster shortcuts; queries of at least two characters use `/player/search`, sourced from Sleeper's 24-hour cached directory, without consuming Odds API quota. Selecting an outside-roster player passes its Sleeper ID to `/player/odds`, which builds an isolated overlay on the regular roster week context; the week/mode/identity/player-specific cache key prevents contamination of standard roster reports. The backend remains the sole source of fitted projection values and graph points. Replace either side without retaining the Dashboard optimizer gap: once modified, the comparison is manual and explicitly disclaims lineup optimization. Missing sportsbook coverage is unknown, not zero. The players ranking remains roster-focused; only the temporary comparison series can include other NFL players.

`/defenses` rows carry the inputs behind every derived number, not just the number: `implied_books` is each sportsbook's game total, opponent spread and resulting implied total from `defense.opponent_implied_breakdown()`, and `range_breakdown` is the σ, the opponent score at each percentile read, the bracket it lands in and the league's points for it, plus the full bracket table whose contributions sum to Mid, from `defense.defense_range_breakdown()`. Both are produced by the same pass that produces the ranked figures, so a shown derivation cannot drift from the number it explains. The browser must format these and never recompute defense math to explain it.

Unsupported starter slots (currently most importantly K) are returned as `unmodeled_slots`; the optimizer must not invent scores just to fill them. Starter positions with no priced candidate are returned as `unfilled_slots`.

## Odds API efficiency

Player props and defense matchup data have separate caches because they use different market sets, but both avoid duplicate calls inside their flow. The NFL event list may stay cached for 12 hours by default, while player-prop event responses refresh after 15 minutes by default because player markets are materially more volatile. Override those separately with `ODDS_TTL` and `PLAYER_ODDS_TTL`.

Dashboard intentionally loads more than Players because its job is two-horizon planning. The frontend starts the next-week defense request, loads the current-week Mid lineup, then requests the current-week defense list. In normal/cache modes the lineup call has already populated the service's current-week defense cache, so the shortlist request reuses it instead of fetching the same games twice. `fresh` remains an explicit instruction to bypass reusable service data.

Opening Players does not automatically load defense data. Opening Defenses/Lineup after Dashboard normally reuses the response/service caches for matching identity, mode and week.

The selected player's `/player/odds` evidence may preload while Players is active so the inspector is immediately useful. That request shares `_load_week_context()` with `/projections`, so it normally reuses normalized current-week odds rather than triggering a sportsbook fetch for that player. Target movement is always client-only.

## Automated runtime gate

Feature/main CI builds the exact Dockerfile, runs the image, verifies `/health` and `/`, then launches Chromium with Playwright against the production-served React bundle. Browser application-data requests are intercepted with deterministic fixtures, so the smoke test spends zero Odds API quota and does not depend on Sleeper availability.

The runtime smoke covers:

- fresh-browser username → league → team setup and cookie persistence;
- Dashboard as the default destination, including ideal/best-remaining lineup, bench pressure, start/sit comparison drill-down and two-week defense summary;
- primary navigation plus browser-history restoration of destination/week context;
- linked player ranking/chart/inspector behavior and Target FP;
- continuous yardage density, discrete exact-value PMF and low-granularity threshold-gauge rendering;
- stat metric evidence, consensus/source-line explanation and sportsbook rows;
- operational odds data mode reaching API requests;
- Change league preserving the active identity when canceled;
- defense comparison;
- Floor/Mid/Ceiling Lineup switching, locked-slot display and unsupported slots.

This catches broken multi-stage Docker builds, compiled static assets, React wiring and primary interaction regressions. Watchtower/GHCR/Unraid-specific behavior remains an optional deployment smoke test when those systems themselves change.

## Weekly windows

`weekly_windows.resolve_week_windows()` keeps its schedule-aware fallback so a preseason calendar window with no games can still resolve the next posted NFL slate.

## Documentation invariants

- User-visible behavior/endpoints: update README in the same change.
- Architecture/reasoning: update this file.
- Process changes: update CONTRIBUTING explicitly.
- Durable model behavior belongs in `docs/fantasy-projection-methodology.md`.
- Durable UI and visualization behavior belongs in `docs/design.md`; implementation choices stay here.

## Odds loading diagnostics

`perf.py` scopes timing logs to odds-data HTTP requests, with a server-generated
request ID propagated to provider worker threads. Use static stage labels and
safe numeric/cache metadata only; never log provider URLs, raw exceptions, or
user/player identity in these lines. `Server-Timing` and `X-Request-ID` correlate
browser HTTP timings with the server. Instrumentation must not trigger refreshes,
alter cache behavior, or treat concurrent timings as additive.
