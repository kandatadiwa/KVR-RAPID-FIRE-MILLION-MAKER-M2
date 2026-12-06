from __future__ import annotations

from typing import Any


def build_scenario_hypotheses(
    context: dict[str, Any] | None,
    ema_interactions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Rank short-term market scenarios using explicit heuristic evidence points.

    Scores are ordinal evidence weights, not probabilities, expected returns, or
    calibrated confidence. The result is observation-only and never authorizes an order.
    """
    empty = {
        "status": "INSUFFICIENT_DATA",
        "favored_scenario": "NO_CLEAR_EDGE",
        "ranking_method": "UNWEIGHTED_EVIDENCE_POINTS_NOT_PROBABILITY",
        "scenarios": [],
    }
    if not isinstance(context, dict) or context.get("status") != "READY":
        return empty

    m15 = str(context.get("m15_ema_bias") or "NEUTRAL")
    m5 = str(context.get("m5_structure_bias") or "NEUTRAL")
    m1 = str(context.get("m1_ema_bias") or "NEUTRAL")
    event = str(context.get("m5_structure_event") or "NONE")
    sweep = str(context.get("m5_liquidity_sweep") or "NONE")
    displacement = str(context.get("m5_displacement") or "NONE")
    equal_high = bool(context.get("m5_equal_high_liquidity"))
    equal_low = bool(context.get("m5_equal_low_liquidity"))

    reaction_directions: dict[str, set[str]] = {"UP": set(), "DOWN": set()}
    for interaction in ema_interactions or []:
        if str(interaction.get("reaction_state")) not in {
            "REJECTION_CONFIRMED", "RECLAIM_CONFIRMED",
        }:
            continue
        direction = str(interaction.get("reaction_direction") or "NONE").upper()
        ema_name = str(interaction.get("ema") or "").upper()
        if direction in reaction_directions and ema_name in {"EMA9", "EMA21", "EMA50"}:
            reaction_directions[direction].add(ema_name)

    definitions = {
        "BULLISH_CONTINUATION": {
            "direction": "BULLISH",
            "next_confirmation": (
                "M1 bullish EMA alignment holds while M5 forms a higher low "
                "or confirms bullish displacement"
            ),
            "invalidation": (
                "M5 closes below the latest confirmed protected swing low "
                "and M1 loses bullish EMA structure"
            ),
        },
        "BEARISH_CONTINUATION": {
            "direction": "BEARISH",
            "next_confirmation": (
                "M1 bearish EMA alignment holds while M5 forms a lower high "
                "or confirms bearish displacement"
            ),
            "invalidation": (
                "M5 closes above the latest confirmed protected swing high "
                "and M1 loses bearish EMA structure"
            ),
        },
        "BULLISH_REVERSAL": {
            "direction": "BULLISH",
            "next_confirmation": (
                "Sell-side sweep is followed by bullish displacement and "
                "a confirmed bullish M5 market-structure shift"
            ),
            "invalidation": (
                "Price accepts below the swept sell-side liquidity low "
                "before bullish structure is established"
            ),
        },
        "BEARISH_REVERSAL": {
            "direction": "BEARISH",
            "next_confirmation": (
                "Buy-side sweep is followed by bearish displacement and "
                "a confirmed bearish M5 market-structure shift"
            ),
            "invalidation": (
                "Price accepts above the swept buy-side liquidity high "
                "before bearish structure is established"
            ),
        },
        "RANGE_OR_ROTATION": {
            "direction": "NEUTRAL",
            "next_confirmation": (
                "Wait for price to reject range extremes or for a completed-candle "
                "displacement and structure break"
            ),
            "invalidation": (
                "A confirmed M5 BOS/MSS with directional displacement "
                "and aligned M15/M1 context"
            ),
        },
    }
    evidence: dict[str, dict[str, Any]] = {
        key: {"support": [], "opposition": []} for key in definitions
    }

    def add(scenario: str, side: str, points: int, message: str) -> None:
        evidence[scenario][side].append({"points": points, "evidence": message})

    bull = "BULLISH"
    bear = "BEARISH"
    # Continuation evidence: agreement across higher context, structure, and entry bias.
    if m15 == bull:
        add("BULLISH_CONTINUATION", "support", 2, "M15 EMA 9/21/50 context is bullish")
        add("BEARISH_CONTINUATION", "opposition", 2, "M15 EMA context is not bearish")
    elif m15 == bear:
        add("BEARISH_CONTINUATION", "support", 2, "M15 EMA 9/21/50 context is bearish")
        add("BULLISH_CONTINUATION", "opposition", 2, "M15 EMA context is not bullish")
    if m5 == bull:
        add("BULLISH_CONTINUATION", "support", 2, "M5 confirmed swing sequence is bullish")
        add("BEARISH_CONTINUATION", "opposition", 2, "M5 structure is not bearish")
    elif m5 == bear:
        add("BEARISH_CONTINUATION", "support", 2, "M5 confirmed swing sequence is bearish")
        add("BULLISH_CONTINUATION", "opposition", 2, "M5 structure is not bullish")
    if m1 == bull:
        add("BULLISH_CONTINUATION", "support", 1, "M1 EMA 9/21/50 entry bias is bullish")
        add("BEARISH_CONTINUATION", "opposition", 1, "M1 entry bias is not bearish")
    elif m1 == bear:
        add("BEARISH_CONTINUATION", "support", 1, "M1 EMA 9/21/50 entry bias is bearish")
        add("BULLISH_CONTINUATION", "opposition", 1, "M1 entry bias is not bullish")

    if event == "BOS_BULLISH":
        add("BULLISH_CONTINUATION", "support", 2, "M5 closed candle confirmed a bullish BOS")
        add(
            "BEARISH_CONTINUATION", "opposition", 2,
            "M5 bullish BOS contradicts bearish continuation",
        )
    elif event == "BOS_BEARISH":
        add("BEARISH_CONTINUATION", "support", 2, "M5 closed candle confirmed a bearish BOS")
        add(
            "BULLISH_CONTINUATION", "opposition", 2,
            "M5 bearish BOS contradicts bullish continuation",
        )
    elif event == "MSS_BULLISH":
        add("BULLISH_REVERSAL", "support", 3, "M5 closed candle confirmed a bullish MSS")
        add(
            "BEARISH_CONTINUATION", "opposition", 2,
            "M5 bullish MSS challenges bearish continuation",
        )
    elif event == "MSS_BEARISH":
        add("BEARISH_REVERSAL", "support", 3, "M5 closed candle confirmed a bearish MSS")
        add(
            "BULLISH_CONTINUATION", "opposition", 2,
            "M5 bearish MSS challenges bullish continuation",
        )

    if sweep == "SELL_SIDE_LIQUIDITY_SWEPT":
        add(
            "BULLISH_REVERSAL", "support", 2,
            "M5 swept sell-side liquidity and closed back above the level",
        )
        add(
            "BEARISH_CONTINUATION", "opposition", 1,
            "Sell-side sweep warns of possible downside exhaustion",
        )
    elif sweep == "BUY_SIDE_LIQUIDITY_SWEPT":
        add(
            "BEARISH_REVERSAL", "support", 2,
            "M5 swept buy-side liquidity and closed back below the level",
        )
        add(
            "BULLISH_CONTINUATION", "opposition", 1,
            "Buy-side sweep warns of possible upside exhaustion",
        )
    elif sweep == "BOTH_SIDES_SWEPT":
        for name in ("BULLISH_CONTINUATION", "BEARISH_CONTINUATION",
                     "BULLISH_REVERSAL", "BEARISH_REVERSAL"):
            add(name, "opposition", 1, "Both sides were swept; directional intent is unclear")

    if displacement == "BULLISH":
        add("BULLISH_CONTINUATION", "support", 2, "M5 printed a bullish displacement candle")
        if event == "MSS_BULLISH" or sweep == "SELL_SIDE_LIQUIDITY_SWEPT":
            add(
                "BULLISH_REVERSAL", "support", 2,
                "Bullish displacement follows a bullish MSS or sell-side sweep",
            )
        add(
            "BEARISH_CONTINUATION", "opposition", 2,
            "Bullish displacement opposes bearish continuation",
        )
        add("BEARISH_REVERSAL", "opposition", 2, "Bullish displacement opposes bearish reversal")
    elif displacement == "BEARISH":
        add("BEARISH_CONTINUATION", "support", 2, "M5 printed a bearish displacement candle")
        if event == "MSS_BEARISH" or sweep == "BUY_SIDE_LIQUIDITY_SWEPT":
            add(
                "BEARISH_REVERSAL", "support", 2,
                "Bearish displacement follows a bearish MSS or buy-side sweep",
            )
        add(
            "BULLISH_CONTINUATION", "opposition", 2,
            "Bearish displacement opposes bullish continuation",
        )
        add("BULLISH_REVERSAL", "opposition", 2, "Bearish displacement opposes bullish reversal")

    if reaction_directions["UP"]:
        names = ", ".join(sorted(reaction_directions["UP"]))
        add("BULLISH_CONTINUATION", "support", 2, f"Confirmed upward EMA reaction: {names}")
        add("BULLISH_REVERSAL", "support", 1, f"Confirmed upward EMA reclaim/rejection: {names}")
        add("BEARISH_CONTINUATION", "opposition", 1, f"Upward EMA reaction: {names}")
    if reaction_directions["DOWN"]:
        names = ", ".join(sorted(reaction_directions["DOWN"]))
        add("BEARISH_CONTINUATION", "support", 2, f"Confirmed downward EMA reaction: {names}")
        add("BEARISH_REVERSAL", "support", 1, f"Confirmed downward EMA reclaim/rejection: {names}")
        add("BULLISH_CONTINUATION", "opposition", 1, f"Downward EMA reaction: {names}")

    if m15 == m5 == m1 == "NEUTRAL":
        add("RANGE_OR_ROTATION", "support", 3, "M15, M5 and M1 directional readings are neutral")
    if event == "NONE":
        add("RANGE_OR_ROTATION", "support", 1, "No completed M5 BOS/MSS event is present")
    if displacement == "NONE":
        add("RANGE_OR_ROTATION", "support", 1, "No qualifying M5 displacement candle is present")
    if equal_high and equal_low:
        add(
            "RANGE_OR_ROTATION", "support", 1,
            "Equal-high and equal-low liquidity pools bracket price",
        )
    if event != "NONE" or displacement != "NONE":
        add(
            "RANGE_OR_ROTATION", "opposition", 2,
            "Directional M5 structure/displacement is present",
        )

    ranked: list[dict[str, Any]] = []
    for name, definition in definitions.items():
        support = evidence[name]["support"]
        opposition = evidence[name]["opposition"]
        support_points = sum(int(item["points"]) for item in support)
        opposition_points = sum(int(item["points"]) for item in opposition)
        net_points = support_points - opposition_points
        status = (
            "CANDIDATE" if support_points >= 4 and net_points >= 3
            else "WATCH"
        )
        ranked.append({
            "scenario": name,
            "direction": definition["direction"],
            "status": status,
            "support_points": support_points,
            "opposition_points": opposition_points,
            "net_evidence_points": net_points,
            "supporting_evidence": support,
            "opposing_evidence": opposition,
            "next_confirmation": definition["next_confirmation"],
            "invalidation": definition["invalidation"],
        })
    ranked.sort(
        key=lambda item: (
            int(item["net_evidence_points"]),
            int(item["support_points"]),
            int(item["opposition_points"]),
        ),
        reverse=True,
    )
    favored = "NO_CLEAR_EDGE"
    if ranked:
        first = ranked[0]
        second_score = int(ranked[1]["net_evidence_points"]) if len(ranked) > 1 else 0
        if (
            first["status"] == "CANDIDATE"
            and int(first["net_evidence_points"]) >= 5
            and int(first["net_evidence_points"]) - second_score >= 2
        ):
            favored = str(first["scenario"])
    return {
        "status": "OBSERVATION_ONLY",
        "favored_scenario": favored,
        "ranking_method": "UNWEIGHTED_EVIDENCE_POINTS_NOT_PROBABILITY",
        "calibration_status": "NOT_CALIBRATED",
        "horizon": "SHORT_TERM_HYPOTHESIS_NO_FIXED_BAR_HORIZON_VALIDATED",
        "scenarios": ranked,
    }
