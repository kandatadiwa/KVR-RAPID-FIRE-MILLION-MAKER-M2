from __future__ import annotations

from collections import defaultdict
from statistics import median
from typing import Any


def reconcile_broker_deals(deals: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Aggregate MT5 deal history by position identifier without inventing fills.

    Entry/exit classifications come from the broker's DEAL_ENTRY_* constants.
    Reversal (INOUT) records are deliberately marked for review because a single
    deal both closes and opens exposure and must not be silently misallocated.
    """
    grouped: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for deal in deals:
        position_id = int(deal.get("position_id") or 0)
        if position_id > 0:
            grouped[position_id].append(deal)

    reconciled: list[dict[str, Any]] = []
    for position_id, rows in grouped.items():
        rows.sort(key=lambda row: (int(row.get("time_msc") or 0), int(row.get("ticket") or 0)))
        entries = [row for row in rows if row.get("entry_name") == "IN"]
        exits = [row for row in rows if row.get("entry_name") in {"OUT", "OUT_BY"}]
        reversals = [row for row in rows if row.get("entry_name") == "INOUT"]
        unknown = [
            row for row in rows
            if row.get("entry_name") not in {"IN", "OUT", "OUT_BY", "INOUT"}
        ]

        entry_volume = sum(float(row.get("volume") or 0.0) for row in entries)
        exit_volume = sum(float(row.get("volume") or 0.0) for row in exits)
        open_volume = max(0.0, entry_volume - exit_volume)
        tolerance = 1e-8
        if reversals or unknown or not entries:
            status = "REVIEW_REQUIRED"
        elif open_volume <= tolerance:
            status = "CLOSED"
            open_volume = 0.0
        elif exit_volume > tolerance:
            status = "PARTIALLY_CLOSED"
        else:
            status = "OPEN"

        entry_notional = sum(
            float(row.get("price") or 0.0) * float(row.get("volume") or 0.0)
            for row in entries
        )
        exit_notional = sum(
            float(row.get("price") or 0.0) * float(row.get("volume") or 0.0)
            for row in exits
        )
        entry_average = (
            round(entry_notional / entry_volume, 8)
            if entry_volume > tolerance
            else None
        )
        exit_average = (
            round(exit_notional / exit_volume, 8)
            if exit_volume > tolerance
            else None
        )

        first_entry = entries[0] if entries else rows[0]
        last_exit = exits[-1] if exits and status == "CLOSED" else None
        realized_profit = sum(float(row.get("profit") or 0.0) for row in rows)
        commission = sum(float(row.get("commission") or 0.0) for row in rows)
        swap = sum(float(row.get("swap") or 0.0) for row in rows)
        fee = sum(float(row.get("fee") or 0.0) for row in rows)
        reconciled.append({
            "position_id": position_id,
            "symbol": str(first_entry.get("symbol") or rows[0].get("symbol") or ""),
            "direction": (
                str(first_entry.get("type_name") or "UNKNOWN")
                if first_entry.get("type_name") in {"BUY", "SELL"}
                else "UNKNOWN"
            ),
            "status": status,
            "entry_time": int(first_entry.get("time") or 0) if entries else None,
            "close_time": int(last_exit.get("time") or 0) if last_exit else None,
            "entry_volume": round(entry_volume, 8),
            "closed_volume": round(exit_volume, 8),
            "open_volume": round(open_volume, 8),
            "average_entry_price": entry_average,
            "average_exit_price": exit_average,
            "deal_count": len(rows),
            "deal_tickets": [int(row.get("ticket") or 0) for row in rows],
            "realized_profit": round(realized_profit, 8),
            "commission": round(commission, 8),
            "swap": round(swap, 8),
            "fee": round(fee, 8),
            "realized_net_pnl": round(realized_profit + commission + swap + fee, 8),
            "requires_review": bool(reversals or unknown or not entries),
        })

    return sorted(
        reconciled,
        key=lambda item: (item["entry_time"] or 0, item["position_id"]),
    )



_CAMPAIGN_CONTEXT_FIELDS = (
    "signal_reference_price",
    "signal_stop_loss",
    "signal_take_profit",
    "signal_trigger_price",
    "signal_atr",
    "signal_score",
    "signal_regime",
    "signal_spread",
    "signal_spread_atr_fraction",
)


def attach_campaign_metadata(
    positions: list[dict[str, Any]],
    deals: list[dict[str, Any]],
    execution_events: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Link broker positions to submitted-order campaigns and original signal context.

    MT5 deal.order is matched to ORDER_SUBMITTED.ticket. A position is only
    marked MATCHED when every associated KVR order resolves to one campaign.
    Signal context is marked COMPLETE only when every linked order agrees.
    """
    orders_by_ticket: dict[int, dict[str, Any]] = {}
    for event in execution_events:
        if event.get("event") != "ORDER_SUBMITTED":
            continue
        ticket = int(event.get("ticket") or 0)
        campaign_id = str(event.get("campaign_id") or "")
        if ticket > 0 and campaign_id:
            orders_by_ticket[ticket] = event

    orders_by_position: dict[int, set[int]] = defaultdict(set)
    for deal in deals:
        position_id = int(deal.get("position_id") or 0)
        order_ticket = int(deal.get("order") or 0)
        if position_id > 0 and order_ticket > 0:
            orders_by_position[position_id].add(order_ticket)

    enriched: list[dict[str, Any]] = []
    for position in positions:
        item = dict(position)
        order_tickets = sorted(orders_by_position.get(int(item["position_id"]), set()))
        events = [
            orders_by_ticket[ticket]
            for ticket in order_tickets
            if ticket in orders_by_ticket
        ]
        campaigns = {str(event["campaign_id"]) for event in events}
        item["campaign_order_tickets"] = order_tickets
        item["campaign_order_count"] = len(order_tickets)
        fully_resolved = bool(order_tickets) and len(events) == len(order_tickets)
        matched = fully_resolved and len(campaigns) == 1
        item["campaign_id"] = next(iter(campaigns)) if matched else None

        context_conflict = False
        context_partial = False
        for field in _CAMPAIGN_CONTEXT_FIELDS:
            values = [event.get(field) for event in events]
            present = [value for value in values if value is not None]
            distinct = {str(value) for value in present}
            if len(distinct) > 1:
                context_conflict = True
            if len(present) < len(events):
                context_partial = True
            item[field] = (
                present[0]
                if matched and len(present) == len(events) and len(distinct) == 1
                else None
            )

        signal_times = {
            int(event["signal_bar_time"])
            for event in events
            if event.get("signal_bar_time") is not None
        }
        item["signal_bar_time"] = (
            next(iter(signal_times))
            if matched and len(signal_times) == 1
            and all(event.get("signal_bar_time") is not None for event in events)
            else None
        )
        requested_volumes = [event.get("requested_volume") for event in events]
        volume_values = [
            float(value) for value in requested_volumes if value is not None
        ]
        volumes_complete = bool(requested_volumes) and (
            len(volume_values) == len(requested_volumes)
        )
        if matched and not volumes_complete:
            context_partial = True
        item["requested_volume_total"] = (
            round(sum(volume_values, 0.0), 8)
            if matched and volumes_complete
            else None
        )
        if not matched:
            item["signal_context_status"] = "UNAVAILABLE"
        elif context_conflict or len(signal_times) > 1:
            item["signal_context_status"] = "CONFLICT"
        elif context_partial or item["signal_bar_time"] is None:
            item["signal_context_status"] = "PARTIAL"
        else:
            item["signal_context_status"] = "COMPLETE"

        if len(campaigns) > 1:
            item["campaign_link_status"] = "MULTIPLE_CAMPAIGNS_REVIEW"
        elif matched:
            item["campaign_link_status"] = "MATCHED"
        elif campaigns:
            item["campaign_link_status"] = "PARTIAL_MATCH"
        else:
            item["campaign_link_status"] = "UNMATCHED"
        enriched.append(item)
    return enriched



def summarize_closed_positions(
    positions: list[dict[str, Any]],
) -> dict[str, Any]:
    """Return descriptive broker P/L statistics for unambiguous closed positions."""
    completed = [
        item for item in positions
        if item.get("status") == "CLOSED" and not item.get("requires_review", False)
    ]

    def aggregate(rows: list[dict[str, Any]]) -> dict[str, Any]:
        pnl_values = [
            float(item.get("realized_net_pnl") or 0.0)
            for item in rows
        ]
        wins = sum(value > 0 for value in pnl_values)
        losses = sum(value < 0 for value in pnl_values)
        gross_profit = sum(value for value in pnl_values if value > 0)
        gross_loss = abs(sum(value for value in pnl_values if value < 0))
        holding_seconds = [
            int(item["close_time"]) - int(item["entry_time"])
            for item in rows
            if item.get("entry_time") is not None
            and item.get("close_time") is not None
            and int(item["close_time"]) >= int(item["entry_time"])
        ]
        count = len(pnl_values)
        return {
            "position_count": count,
            "win_count": wins,
            "loss_count": losses,
            "breakeven_count": count - wins - losses,
            "win_rate": wins / count if count else None,
            "gross_profit": round(gross_profit, 8),
            "gross_loss": round(gross_loss, 8),
            "profit_factor": (
                round(gross_profit / gross_loss, 8) if gross_loss > 0 else None
            ),
            "average_net_pnl": (
                round(sum(pnl_values) / count, 8) if count else None
            ),
            "median_net_pnl": round(float(median(pnl_values)), 8) if count else None,
            "median_holding_seconds": (
                int(median(holding_seconds)) if holding_seconds else None
            ),
        }

    def breakdown(field: str) -> list[dict[str, Any]]:
        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for item in completed:
            grouped[str(item.get(field) or "UNKNOWN")].append(item)
        return [
            {"key": key, **aggregate(rows)}
            for key, rows in sorted(grouped.items())
        ]

    return {
        **aggregate(completed),
        "by_symbol": breakdown("symbol"),
        "by_direction": breakdown("direction"),
        "by_signal_regime": breakdown("signal_regime"),
        "interpretation": (
            "Descriptive DEMO results only; early sample metrics do not validate "
            "a trading edge or authorize strategy changes."
        ),
    }
