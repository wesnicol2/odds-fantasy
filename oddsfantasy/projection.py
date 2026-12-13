"""Build the canonical fantasy-points probability curve for one player.

Each sportsbook market is reconstructed in :mod:`oddsfantasy.market_math`, each
sampled stat is scored with the league rules in :mod:`oddsfantasy.scoring`, and
the stat point values are summed into one player-level distribution. Floor,
mid and ceiling are the 10th, 50th and 90th percentiles of that same curve.

Kickers are the one deliberate exception to league-rule scoring: the sportsbook
``player_kicking_points`` market already measures scoreboard kicking points
(three per made field goal, one per made extra point). Without field-goal
distance/miss markets there is no honest way to translate that into every
Sleeper kicker ruleset, so K projections keep the market's point unit as an
explicitly labeled comparison proxy instead of inventing kick distances.
"""

from __future__ import annotations

import bisect
import random
from dataclasses import dataclass, field

from . import perf
from .aggregator import PLAYER_POSITION_META_KEY
from .market_math import (
    CountDistribution,
    build_distribution,
    collect_anchors,
    is_continuous_market,
    is_count_market,
)
from .scoring import ScoringConfig

DEFAULT_DRAWS = 4000
CONTINUOUS_BUCKETS = 128
DEFAULT_SEED = 20260822
COMBINED_SEED_OFFSET = 104729

# Yardage a running back and a pass catcher earn in different markets. Summing
# them is the only apples-to-apples yardage comparison across those positions.
COMBINED_YARDAGE_KEY = "rush_reception_yds"
COMBINED_YARDAGE_MARKETS = ("player_rush_yds", "player_reception_yds")

KICKER_MARKET_KEY = "player_kicking_points"
KICKER_PROXY_NOTE = (
    "Kicker ranges use sportsbook kicking points (3 per made field goal, 1 per made extra "
    "point). Sleeper field-goal distance bonuses, per-yard scoring, and miss penalties are "
    "not priced by this market."
)

FLOOR_PERCENTILE = 0.10
MID_PERCENTILE = 0.50
CEILING_PERCENTILE = 0.90

# A fantasy-points comparison is only meaningful when the main markets that
# describe a position's normal scoring path are all usable. Peripheral markets
# (for example a WR rushing prop) remain optional; their absence must not make
# every player at that position look incomplete.
REQUIRED_MARKETS_BY_POSITION: dict[str, tuple[str, ...]] = {
    "QB": (
        "player_pass_yds",
        "player_pass_tds",
        "player_pass_interceptions",
        "player_rush_yds",
        "player_anytime_td",
    ),
    "RB": (
        "player_rush_yds",
        "player_reception_yds",
        "player_anytime_td",
    ),
    "WR": ("player_reception_yds", "player_anytime_td"),
    "TE": ("player_reception_yds", "player_anytime_td"),
    "K": (KICKER_MARKET_KEY,),
}


@dataclass
class StatProjection:
    market_key: str
    distribution: object
    stat_range: tuple[float, float, float]
    expected_points: float
    # Mean of the stat itself, in the stat's own unit. Unlike the percentiles
    # this is additive across markets, which is what lets a combined yardage
    # mean be a plain sum.
    mean: float = 0.0
    values: list[float] = field(default_factory=list)
    point_values: list[float] = field(default_factory=list)
    cumulative_weights: list[float] = field(default_factory=list)


@dataclass
class PlayerProjection:
    floor: float
    mid: float
    ceiling: float
    mean: float
    stats: dict[str, StatProjection] = field(default_factory=dict)
    samples: list[float] = field(default_factory=list)
    required_markets: tuple[str, ...] = ()
    missing_markets: tuple[str, ...] = ()
    projection_note: str | None = None

    @property
    def per_market_ranges(self) -> dict[str, tuple[float, float, float]]:
        return {key: stat.stat_range for key, stat in self.stats.items()}

    @property
    def has_projection(self) -> bool:
        """Whether any usable market evidence produced a fantasy-point projection."""
        return bool(self.stats and self.samples)

    @property
    def has_complete_coverage(self) -> bool:
        """Whether every expected core market is present."""
        return self.has_projection and not self.missing_markets

    @property
    def has_partial_projection(self) -> bool:
        return self.has_projection and bool(self.missing_markets)


def percentile(sorted_values: list[float], q: float) -> float:
    """Linear-interpolated percentile of an already-sorted list."""
    n = len(sorted_values)
    if n == 0:
        return 0.0
    if n == 1:
        return sorted_values[0]
    position = (n - 1) * min(max(q, 0.0), 1.0)
    lower = int(position)
    upper = min(lower + 1, n - 1)
    fraction = position - lower
    return sorted_values[lower] * (1.0 - fraction) + sorted_values[upper] * fraction


@perf.timed("projection.curve")
def survival_curve(samples: list[float], points: int = DEFAULT_DRAWS) -> list[dict[str, float]]:
    """Display ``P(FP >= x)`` from the exact projection samples.

    The default display resolution matches the 4,000 Monte Carlo draws so the
    graph does not manufacture local shape by differencing a coarse curve.
    Floor/mid/ceiling still come from the complete sample set exactly as before.
    """
    if not samples:
        return []
    values = samples if samples == sorted(samples) else sorted(samples)
    lo = min(0.0, values[0])
    hi = values[-1]
    if hi <= lo:
        return [{"x": round(lo, 2), "survival": 1.0}]
    count = max(2, int(points))
    step = (hi - lo) / (count - 1)
    n = len(values)
    out: list[dict[str, float]] = []
    for i in range(count):
        x = lo + i * step
        idx = bisect.bisect_left(values, x)
        out.append({"x": round(x, 2), "survival": round((n - idx) / n, 4)})
    return out


def _base_market_key(market_key: str) -> str:
    return market_key[: -len("_alternate")] if market_key.endswith("_alternate") else market_key


def _position_from_odds(per_bookmaker_odds: dict) -> str | None:
    """Read position metadata attached during weekly odds normalization."""
    for markets in (per_bookmaker_odds or {}).values():
        if not isinstance(markets, dict):
            continue
        metadata = markets.get(PLAYER_POSITION_META_KEY)
        if not isinstance(metadata, dict):
            continue
        position = str(metadata.get("value") or "").upper()
        if position:
            return position
    return None


def required_projection_markets(
    scoring: ScoringConfig,
    position: str | None,
) -> tuple[str, ...]:
    """Core markets required before a player may enter a comparison.

    Receptions become core only when the league actually scores them. The
    yards/TD coverage above remains core because it directly drives standard
    fantasy scoring for the position. K is different: its one required market
    is a labeled sportsbook-points proxy. Unknown positions retain the
    historical behavior so pure projection helpers without roster metadata stay
    generic.
    """
    pos = str(position or "").upper()
    required = list(REQUIRED_MARKETS_BY_POSITION.get(pos, ()))
    if pos in {"RB", "WR", "TE"}:
        reception_scoring = scoring.for_market("player_receptions", position=pos)
        if reception_scoring is not None and reception_scoring.is_scored:
            required.append("player_receptions")
    return tuple(required)


def candidate_markets(
    per_bookmaker_odds: dict,
    scoring: ScoringConfig,
    position: str | None = None,
) -> list[str]:
    """Markets present in the feed that the methodology can model and score."""
    keys: set[str] = set()
    for markets in (per_bookmaker_odds or {}).values():
        if not isinstance(markets, dict):
            continue
        for market_key in markets:
            if market_key == PLAYER_POSITION_META_KEY:
                continue
            keys.add(_base_market_key(str(market_key)))

    resolved_position = str(position or "").upper()
    modeled = [
        key
        for key in sorted(keys)
        if is_count_market(key)
        or is_continuous_market(key)
        or (resolved_position == "K" and key == KICKER_MARKET_KEY)
    ]
    return [
        key
        for key in modeled
        if (resolved_position == "K" and key == KICKER_MARKET_KEY)
        or scoring.for_market(key, position=position) is not None
    ]


def _kicker_stat_projection(per_bookmaker_odds: dict) -> StatProjection | None:
    """Build the explicitly labeled market-points proxy used only for kickers."""
    anchors = collect_anchors(per_bookmaker_odds, KICKER_MARKET_KEY)
    distribution = CountDistribution.from_anchors(anchors)
    if distribution is None:
        return None
    values, weights = distribution.support()
    if not values:
        return None

    # The sportsbook market already quotes points scored by made kicks. Keep
    # those units 1:1 rather than pretending they are the league's fantasy
    # points when distance/miss modifiers are unknowable from this market.
    point_values = list(values)
    expected_points = sum(value * weight for value, weight in zip(values, weights, strict=True))

    cumulative: list[float] = []
    running = 0.0
    for weight in weights:
        running += weight
        cumulative.append(running)

    stat_range = (
        float(distribution.quantile(FLOOR_PERCENTILE)),
        float(distribution.quantile(MID_PERCENTILE)),
        float(distribution.quantile(CEILING_PERCENTILE)),
    )
    return StatProjection(
        market_key=KICKER_MARKET_KEY,
        distribution=distribution,
        stat_range=stat_range,
        expected_points=expected_points,
        mean=expected_points,
        values=list(values),
        point_values=point_values,
        cumulative_weights=cumulative,
    )


def build_stat_projection(
    per_bookmaker_odds: dict,
    market_key: str,
    scoring: ScoringConfig,
    position: str | None = None,
) -> StatProjection | None:
    if str(position or "").upper() == "K" and market_key == KICKER_MARKET_KEY:
        return _kicker_stat_projection(per_bookmaker_odds)

    stat_scoring = scoring.for_market(market_key, position=position)
    if stat_scoring is None:
        return None
    distribution = build_distribution(per_bookmaker_odds, market_key)
    if distribution is None:
        return None

    buckets = 0 if isinstance(distribution, CountDistribution) else CONTINUOUS_BUCKETS
    values, weights = distribution.support(buckets)
    if not values:
        return None

    point_values = [stat_scoring.points_for(v) for v in values]
    expected_points = sum(p * w for p, w in zip(point_values, weights, strict=True))
    stat_mean = sum(value * weight for value, weight in zip(values, weights, strict=True))

    cumulative: list[float] = []
    running = 0.0
    for weight in weights:
        running += weight
        cumulative.append(running)

    stat_range = (
        float(distribution.quantile(FLOOR_PERCENTILE)),
        float(distribution.quantile(MID_PERCENTILE)),
        float(distribution.quantile(CEILING_PERCENTILE)),
    )
    return StatProjection(
        market_key=market_key,
        distribution=distribution,
        stat_range=stat_range,
        expected_points=expected_points,
        mean=stat_mean,
        values=list(values),
        point_values=point_values,
        cumulative_weights=cumulative,
    )


def combined_stat_range(
    stats: dict[str, StatProjection],
    market_keys: tuple[str, ...] = COMBINED_YARDAGE_MARKETS,
    draws: int = DEFAULT_DRAWS,
    seed: int = DEFAULT_SEED,
) -> tuple[float, float, float] | None:
    """Percentiles of the SUM of several stats, drawn rather than added.

    Percentiles are not additive, so a combined 10th/50th/90th cannot be
    obtained by adding each market's own percentiles. This samples the fitted
    component distributions and reads the percentiles of the totals, reusing
    the same cross-stat independence assumption already applied to the
    fantasy-points total. Returns ``None`` when no component market is modeled.
    """
    present = [stats[key] for key in market_keys if key in stats and stats[key].values]
    if not present:
        return None
    if len(present) == 1:
        # Nothing to combine, so use the market's own exact percentiles rather
        # than re-deriving them through sampling error.
        return present[0].stat_range

    per_stat_draws: list[list[float]] = []
    for index, stat in enumerate(present):
        rng = random.Random(seed + COMBINED_SEED_OFFSET + index * 7919)
        per_stat_draws.append(
            rng.choices(stat.values, cum_weights=stat.cumulative_weights, k=draws)
        )

    totals = sorted(map(sum, zip(*per_stat_draws, strict=True)))
    return (
        percentile(totals, FLOOR_PERCENTILE),
        percentile(totals, MID_PERCENTILE),
        percentile(totals, CEILING_PERCENTILE),
    )


@perf.timed("projection.model")
def project_player(
    per_bookmaker_odds: dict,
    scoring_rules: dict | ScoringConfig,
    draws: int = DEFAULT_DRAWS,
    seed: int = DEFAULT_SEED,
    position: str | None = None,
) -> PlayerProjection:
    """Full fantasy-points curve for one player, from their sportsbook odds.

    Position may be supplied explicitly by callers. Normal app data carries the
    same value as non-market metadata from the roster/game plan, so existing
    service call sites automatically get position-aware anytime-TD scoring and
    the K-only kicking-points proxy.
    """
    scoring = (
        scoring_rules
        if isinstance(scoring_rules, ScoringConfig)
        else ScoringConfig.from_settings(scoring_rules)
    )
    resolved_position = (
        str(position or _position_from_odds(per_bookmaker_odds) or "").upper() or None
    )
    required_markets = required_projection_markets(scoring, resolved_position)
    projection_note = KICKER_PROXY_NOTE if resolved_position == "K" else None

    stats: dict[str, StatProjection] = {}
    for market_key in candidate_markets(per_bookmaker_odds, scoring, position=resolved_position):
        try:
            stat = build_stat_projection(
                per_bookmaker_odds,
                market_key,
                scoring,
                position=resolved_position,
            )
        except Exception:
            stat = None
        if stat is not None:
            stats[market_key] = stat

    missing_markets = tuple(key for key in required_markets if key not in stats)
    if not stats:
        return PlayerProjection(
            floor=0.0,
            mid=0.0,
            ceiling=0.0,
            mean=0.0,
            required_markets=required_markets,
            missing_markets=missing_markets,
            projection_note=projection_note,
        )

    per_stat_draws: list[list[float]] = []
    for index, stat in enumerate(stats.values()):
        rng = random.Random(seed + index * 7919)
        per_stat_draws.append(
            rng.choices(stat.point_values, cum_weights=stat.cumulative_weights, k=draws)
        )

    totals = sorted(map(sum, zip(*per_stat_draws, strict=True)))
    mean = sum(stat.expected_points for stat in stats.values())

    return PlayerProjection(
        floor=percentile(totals, FLOOR_PERCENTILE),
        mid=percentile(totals, MID_PERCENTILE),
        ceiling=percentile(totals, CEILING_PERCENTILE),
        mean=mean,
        stats=stats,
        samples=totals,
        required_markets=required_markets,
        missing_markets=missing_markets,
        projection_note=projection_note,
    )
