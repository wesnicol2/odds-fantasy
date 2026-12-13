"""Best-lineup optimization over already-computed player ranges."""

from __future__ import annotations

from functools import cache

from . import perf

DEFAULT_STARTERS = ["QB", "RB", "RB", "WR", "WR", "TE", "FLEX", "K", "DEF"]
SLOT_ELIGIBILITY: dict[str, set[str]] = {
    "QB": {"QB"},
    "RB": {"RB"},
    "WR": {"WR"},
    "TE": {"TE"},
    "FLEX": {"RB", "WR", "TE"},
    "WRRB_FLEX": {"WR", "RB"},
    "REC_FLEX": {"WR", "TE"},
    "SUPER_FLEX": {"QB", "RB", "WR", "TE"},
    "K": {"K"},
    "DEF": {"DEF"},
}
IGNORED_SLOTS = {"BN", "IR", "TAXI"}


def _score(candidate: dict, target: str) -> float | None:
    value = candidate.get(target)
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _starter_slots(roster_positions: list[str] | None) -> tuple[list[str], list[str]]:
    positions = list(roster_positions or DEFAULT_STARTERS)
    modeled: list[str] = []
    unmodeled: list[str] = []
    for raw in positions:
        slot = str(raw or "").upper()
        if not slot or slot in IGNORED_SLOTS:
            continue
        if slot in SLOT_ELIGIBILITY:
            modeled.append(slot)
        else:
            unmodeled.append(slot)
    return modeled, unmodeled


@perf.timed("lineup.optimize")
def build_best_lineup(
    players: list[dict],
    target: str = "mid",
    roster_positions: list[str] | None = None,
    defenses: list[dict] | None = None,
    locked_starters: list[dict] | None = None,
    unavailable_names: set[str] | None = None,
) -> dict:
    """Maximize the selected range across only the starter slots still movable.

    ``locked_starters`` are submitted starters whose games have begun. Their
    actual points are sunk outcomes: they remain fixed in their original slot
    and contribute actual points instead of a projection. ``unavailable_names``
    removes already-started bench players from every possible solution.
    """
    if target not in {"floor", "mid", "ceiling"}:
        raise ValueError("target must be floor, mid, or ceiling")

    unavailable = set(unavailable_names or set())
    player_count = len(players)
    candidates = [dict(player) for player in players]
    candidates.extend(
        {
            "name": defense.get("defense"),
            "pos": "DEF",
            "team": defense.get("defense"),
            "floor": defense.get("floor"),
            "mid": defense.get("mid"),
            "ceiling": defense.get("ceiling"),
        }
        for defense in defenses or []
    )

    modeled_slots, unmodeled_slots = _starter_slots(roster_positions)

    locked_by_slot: dict[int, tuple[int, dict]] = {}
    for raw_lock in locked_starters or []:
        try:
            slot_index = int(raw_lock.get("slot_index"))
        except (TypeError, ValueError):
            continue
        if slot_index < 0 or slot_index >= len(modeled_slots):
            continue
        name = str(raw_lock.get("name") or "")
        if not name:
            continue
        candidate_index = next(
            (index for index, candidate in enumerate(candidates) if candidate.get("name") == name),
            None,
        )
        if candidate_index is None:
            candidate_index = len(candidates)
            candidates.append(
                {
                    "name": name,
                    "pos": raw_lock.get("pos"),
                    "team": raw_lock.get("team"),
                    "floor": None,
                    "mid": None,
                    "ceiling": None,
                }
            )
        locked_by_slot[slot_index] = (candidate_index, dict(raw_lock))

    eligible_by_slot: list[list[int]] = []
    for slot in modeled_slots:
        eligible_positions = SLOT_ELIGIBILITY[slot]
        eligible_by_slot.append(
            [
                index
                for index, candidate in enumerate(candidates)
                if (
                    candidate.get("name") not in unavailable
                    and candidate.get("pos") in eligible_positions
                    and _score(candidate, target) is not None
                )
            ]
        )

    def canonicalize(choices: tuple[int | None, ...]) -> tuple[int | None, ...]:
        """Place strongest selected players in native slots before flexible slots.

        Only movable same-position players can swap; locks, eligibility,
        selected players, and the total optimization score stay unchanged.
        """
        result = list(choices)
        for position in ("QB", "RB", "WR", "TE", "K", "DEF"):
            indices = [
                i
                for i, choice in enumerate(choices)
                if choice is not None
                and i not in locked_by_slot
                and candidates[choice].get("pos") == position
            ]
            indices.sort(key=lambda i: (modeled_slots[i] != position, i))
            ranked = sorted(
                (choices[i] for i in indices),
                key=lambda choice: (-float(_score(candidates[choice], target)), choice),
            )
            for i, choice in zip(indices, ranked, strict=True):
                result[i] = choice
        return tuple(result)

    def optimize(required_candidate: int | None = None) -> tuple[float, tuple[int | None, ...]]:
        required_bit = 1 << required_candidate if required_candidate is not None else 0

        @cache
        def solve(slot_index: int, used_mask: int) -> tuple[float, tuple[int | None, ...]]:
            if slot_index >= len(modeled_slots):
                if required_candidate is not None and not used_mask & required_bit:
                    return float("-inf"), ()
                return 0.0, ()

            locked = locked_by_slot.get(slot_index)
            if locked is not None:
                candidate_index, lock = locked
                bit = 1 << candidate_index
                if used_mask & bit:
                    return float("-inf"), ()
                rest_total, rest_choices = solve(slot_index + 1, used_mask | bit)
                if rest_total == float("-inf"):
                    return rest_total, ()
                actual = lock.get("actual_points")
                actual_points = float(actual) if isinstance(actual, (int, float)) else 0.0
                return actual_points + rest_total, (candidate_index, *rest_choices)

            best_total = float("-inf")
            best_choices: tuple[int | None, ...] | None = None
            for candidate_index in eligible_by_slot[slot_index]:
                bit = 1 << candidate_index
                if used_mask & bit:
                    continue
                rest_total, rest_choices = solve(slot_index + 1, used_mask | bit)
                score = _score(candidates[candidate_index], target)
                if score is None or rest_total == float("-inf"):
                    continue
                total = score + rest_total
                if total > best_total:
                    best_total = total
                    best_choices = (candidate_index, *rest_choices)

            if best_choices is None:
                rest_total, rest_choices = solve(slot_index + 1, used_mask)
                return rest_total, (None, *rest_choices)
            return best_total, best_choices

        total, choices = solve(0, 0)
        return total, canonicalize(choices) if total != float("-inf") else choices

    def lineup_rows(choices: tuple[int | None, ...]) -> tuple[list[dict], list[str]]:
        rows: list[dict] = []
        unfilled_slots: list[str] = []
        for slot_index, (slot, choice) in enumerate(zip(modeled_slots, choices, strict=True)):
            if choice is None:
                unfilled_slots.append(slot)
                continue
            candidate = candidates[choice]
            locked = locked_by_slot.get(slot_index)
            lock = locked[1] if locked is not None else None
            if lock is not None:
                actual = lock.get("actual_points")
                selected_points = float(actual) if isinstance(actual, (int, float)) else None
            else:
                selected_points = float(_score(candidate, target) or 0.0)
            rows.append(
                {
                    "slot": slot,
                    "slot_index": slot_index,
                    "name": candidate.get("name"),
                    "pos": candidate.get("pos"),
                    "team": candidate.get("team"),
                    "points": round(selected_points, 2) if selected_points is not None else None,
                    "floor": candidate.get("floor") if lock is None else None,
                    "mid": candidate.get("mid") if lock is None else None,
                    "ceiling": candidate.get("ceiling") if lock is None else None,
                    "projection_note": candidate.get("projection_note") if lock is None else None,
                    "coverage_status": candidate.get("coverage_status") if lock is None else None,
                    "missing_markets": (
                        list(candidate.get("missing_markets") or []) if lock is None else []
                    ),
                    "data_status": candidate.get("data_status") if lock is None else None,
                    "locked": lock is not None,
                    "actual_points": (
                        round(selected_points, 2)
                        if lock is not None and selected_points is not None
                        else None
                    ),
                }
            )
        return rows, unfilled_slots

    total, choices = optimize()
    rows, unfilled_slots = lineup_rows(choices)
    baseline_total = total if total != float("-inf") else 0.0
    baseline_indices = {choice for choice in choices if choice is not None}
    baseline_slot_by_index = {
        choice: slot
        for slot, choice in zip(modeled_slots, choices, strict=True)
        if choice is not None
    }
    baseline_slot_index_by_index = {
        choice: slot_index for slot_index, choice in enumerate(choices) if choice is not None
    }

    bench_pressure: list[dict] = []
    modeled_player_positions = {
        position
        for slot in modeled_slots
        if slot != "DEF"
        for position in SLOT_ELIGIBILITY[slot]
        if position != "DEF"
    }
    for candidate_index, candidate in enumerate(candidates[:player_count]):
        if candidate_index in baseline_indices:
            continue
        if candidate.get("name") in unavailable:
            continue
        if candidate.get("pos") not in modeled_player_positions:
            continue
        candidate_score = _score(candidate, target)
        if candidate_score is None:
            continue

        forced_total, forced_choices = optimize(required_candidate=candidate_index)
        if forced_total == float("-inf"):
            continue
        forced_indices = {choice for choice in forced_choices if choice is not None}
        displaced_indices = [
            choice
            for choice in choices
            if choice is not None and choice not in forced_indices and choice < len(candidates)
        ]
        displaced_index = displaced_indices[0] if displaced_indices else None
        forced_slot_index = next(
            (
                slot_index
                for slot_index, choice in enumerate(forced_choices)
                if choice == candidate_index
            ),
            None,
        )
        forced_slot = modeled_slots[forced_slot_index] if forced_slot_index is not None else None
        displaced = candidates[displaced_index] if displaced_index is not None else None
        displaced_score = _score(displaced, target) if displaced is not None else None
        direct_gap = (
            round(displaced_score - candidate_score, 2) if displaced_score is not None else None
        )
        bench_pressure.append(
            {
                "name": candidate.get("name"),
                "pos": candidate.get("pos"),
                "team": candidate.get("team"),
                "points": round(candidate_score, 2),
                "projection_note": candidate.get("projection_note"),
                "coverage_status": candidate.get("coverage_status"),
                "missing_markets": list(candidate.get("missing_markets") or []),
                "data_status": candidate.get("data_status"),
                "delta_to_lineup": round(max(0.0, baseline_total - forced_total), 2),
                "direct_fp_gap": direct_gap,
                "displaced_points": round(displaced_score, 2)
                if displaced_score is not None
                else None,
                "slot": forced_slot,
                "slot_index": forced_slot_index,
                "displaces": displaced.get("name") if displaced else None,
                "displaces_slot": (
                    baseline_slot_by_index.get(displaced_index)
                    if displaced_index is not None
                    else None
                ),
                "displaces_slot_index": (
                    baseline_slot_index_by_index.get(displaced_index)
                    if displaced_index is not None
                    else None
                ),
            }
        )

    bench_pressure.sort(
        key=lambda row: (
            row["direct_fp_gap"] if row["direct_fp_gap"] is not None else float("inf"),
            row["delta_to_lineup"],
            -row["points"],
            str(row.get("name") or ""),
        )
    )

    # Coverage is never an optimizer eligibility gate. Keep a lightweight watch
    # for every still-actionable non-starter whose market evidence is incomplete,
    # including players with zero usable lines who cannot receive a numeric score.
    coverage_watch: list[dict] = []
    for candidate_index, candidate in enumerate(candidates[:player_count]):
        if candidate_index in baseline_indices:
            continue
        if candidate.get("name") in unavailable:
            continue
        if candidate.get("pos") not in modeled_player_positions:
            continue
        coverage_status = candidate.get("coverage_status")
        if coverage_status not in {"partial", "missing"}:
            continue
        coverage_watch.append(
            {
                "name": candidate.get("name"),
                "pos": candidate.get("pos"),
                "team": candidate.get("team"),
                "coverage_status": coverage_status,
                "missing_markets": list(candidate.get("missing_markets") or []),
                "has_projection": _score(candidate, target) is not None,
                "data_status": candidate.get("data_status"),
            }
        )

    coverage_watch.sort(
        key=lambda row: (
            row["coverage_status"] == "missing",
            str(row.get("name") or ""),
        )
    )

    actual_points = sum(
        float(lock["actual_points"])
        for _, lock in locked_by_slot.values()
        if isinstance(lock.get("actual_points"), (int, float))
    )
    pending_actual_count = sum(
        not isinstance(lock.get("actual_points"), (int, float))
        for _, lock in locked_by_slot.values()
    )
    return {
        "target": target,
        "lineup": rows,
        "total_points": round(baseline_total, 2) if not pending_actual_count else None,
        "actual_points": round(actual_points, 2),
        "remaining_projected_points": round(baseline_total - actual_points, 2),
        "locked_count": len(locked_by_slot),
        "pending_actual_count": pending_actual_count,
        "decisions_remaining": len(modeled_slots) - len(locked_by_slot),
        "bench_pressure": bench_pressure,
        "coverage_watch": coverage_watch,
        "unmodeled_slots": unmodeled_slots,
        "unfilled_slots": unfilled_slots,
    }
