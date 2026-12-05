from kvr_rapid_fire.broker_journal import reconcile_broker_deals


def deal(
    ticket, entry_name, *, position_id=9001, side="BUY", volume=0.1,
    price=100.0, time=100, profit=0.0, commission=0.0, swap=0.0, fee=0.0,
):
    return {
        "ticket": ticket,
        "position_id": position_id,
        "entry_name": entry_name,
        "type_name": side,
        "symbol": "XAUUSD",
        "volume": volume,
        "price": price,
        "time": time,
        "time_msc": time * 1000,
        "profit": profit,
        "commission": commission,
        "swap": swap,
        "fee": fee,
    }


def test_reconcile_closed_position_aggregates_partial_exit_deals_and_all_costs():
    rows = [
        deal(1, "IN", volume=0.2, price=2000.0, time=100, commission=-0.4),
        deal(2, "OUT", side="SELL", volume=0.1, price=2001.0, time=110,
             profit=10.0, commission=-0.2, swap=-0.1),
        deal(3, "OUT", side="SELL", volume=0.1, price=2002.0, time=120,
             profit=20.0, commission=-0.2, fee=-0.05),
    ]

    result = reconcile_broker_deals(rows)

    assert len(result) == 1
    position = result[0]
    assert position["position_id"] == 9001
    assert position["direction"] == "BUY"
    assert position["status"] == "CLOSED"
    assert position["entry_volume"] == 0.2
    assert position["closed_volume"] == 0.2
    assert position["open_volume"] == 0.0
    assert position["average_entry_price"] == 2000.0
    assert position["average_exit_price"] == 2001.5
    assert position["entry_time"] == 100
    assert position["close_time"] == 120
    assert position["deal_tickets"] == [1, 2, 3]
    assert position["realized_profit"] == 30.0
    assert position["commission"] == -0.8
    assert position["swap"] == -0.1
    assert position["fee"] == -0.05
    assert position["realized_net_pnl"] == 29.05
    assert position["requires_review"] is False


def test_reconcile_partial_close_keeps_remaining_volume_open():
    rows = [
        deal(1, "IN", volume=0.3, price=2000.0, time=100),
        deal(2, "OUT", side="SELL", volume=0.1, price=2001.0, time=110, profit=10.0),
    ]

    position = reconcile_broker_deals(rows)[0]

    assert position["status"] == "PARTIALLY_CLOSED"
    assert position["entry_volume"] == 0.3
    assert position["closed_volume"] == 0.1
    assert position["open_volume"] == 0.2
    assert position["close_time"] is None


def test_reconcile_marks_reversal_and_unclassified_deals_for_review():
    rows = [
        deal(1, "IN", volume=0.1, time=100),
        deal(2, "INOUT", side="SELL", volume=0.2, time=110),
    ]

    position = reconcile_broker_deals(rows)[0]

    assert position["status"] == "REVIEW_REQUIRED"
    assert position["requires_review"] is True


def test_reconcile_ignores_deals_without_position_identifier():
    rows = [deal(1, "IN", position_id=0)]

    assert reconcile_broker_deals(rows) == []



def test_campaign_link_uses_broker_order_ticket_and_preserves_unmatched_positions():
    from kvr_rapid_fire.broker_journal import attach_campaign_metadata

    deals = [
        {"ticket": 1, "order": 101, "position_id": 9001},
        {"ticket": 2, "order": 102, "position_id": 9001},
        {"ticket": 3, "order": 999, "position_id": 9002},
    ]
    positions = [
        {"position_id": 9001, "status": "CLOSED"},
        {"position_id": 9002, "status": "CLOSED"},
    ]
    events = [
        {
            "event": "ORDER_SUBMITTED", "ticket": 101,
            "campaign_id": "KVR-XAUUSD-BUY-100", "signal_bar_time": 100,
            "requested_volume": 0.1, "signal_reference_price": 2000.0,
            "signal_stop_loss": 1990.0, "signal_take_profit": 2020.0,
            "signal_trigger_price": 2001.0, "signal_atr": 5.0,
            "signal_score": 0.8, "signal_regime": "TREND",
            "signal_spread": 0.2, "signal_spread_atr_fraction": 0.04,
        },
        {
            "event": "ORDER_SUBMITTED", "ticket": 102,
            "campaign_id": "KVR-XAUUSD-BUY-100", "signal_bar_time": 100,
            "requested_volume": 0.1, "signal_reference_price": 2000.0,
            "signal_stop_loss": 1990.0, "signal_take_profit": 2020.0,
            "signal_trigger_price": 2001.0, "signal_atr": 5.0,
            "signal_score": 0.8, "signal_regime": "TREND",
            "signal_spread": 0.2, "signal_spread_atr_fraction": 0.04,
        },
    ]

    result = attach_campaign_metadata(positions, deals, events)

    assert result[0]["campaign_link_status"] == "MATCHED"
    assert result[0]["campaign_id"] == "KVR-XAUUSD-BUY-100"
    assert result[0]["signal_bar_time"] == 100
    assert result[0]["campaign_order_tickets"] == [101, 102]
    assert result[0]["campaign_order_count"] == 2
    assert result[0]["requested_volume_total"] == 0.2
    assert result[0]["signal_reference_price"] == 2000.0
    assert result[0]["signal_stop_loss"] == 1990.0
    assert result[0]["signal_regime"] == "TREND"
    assert result[0]["signal_context_status"] == "COMPLETE"
    assert result[1]["campaign_link_status"] == "UNMATCHED"
    assert result[1]["campaign_id"] is None


def test_campaign_link_marks_multiple_campaigns_for_review():
    from kvr_rapid_fire.broker_journal import attach_campaign_metadata

    position = [{"position_id": 9001, "status": "CLOSED"}]
    deals = [
        {"order": 101, "position_id": 9001},
        {"order": 102, "position_id": 9001},
    ]
    events = [
        {"event": "ORDER_SUBMITTED", "ticket": 101, "campaign_id": "CAMPAIGN-A"},
        {"event": "ORDER_SUBMITTED", "ticket": 102, "campaign_id": "CAMPAIGN-B"},
    ]

    result = attach_campaign_metadata(position, deals, events)

    assert result[0]["campaign_link_status"] == "MULTIPLE_CAMPAIGNS_REVIEW"
    assert result[0]["campaign_id"] is None


def test_campaign_link_reports_partial_when_any_broker_order_is_unmatched():
    from kvr_rapid_fire.broker_journal import attach_campaign_metadata

    positions = [{"position_id": 9003, "status": "CLOSED"}]
    deals = [
        {"order": 201, "position_id": 9003},
        {"order": 202, "position_id": 9003},
    ]
    events = [{
        "event": "ORDER_SUBMITTED",
        "ticket": 201,
        "campaign_id": "CAMPAIGN-C",
        "signal_bar_time": 300,
    }]

    result = attach_campaign_metadata(positions, deals, events)

    assert result[0]["campaign_link_status"] == "PARTIAL_MATCH"
    assert result[0]["campaign_id"] is None
    assert result[0]["signal_bar_time"] is None


def test_campaign_context_conflicts_are_not_silently_collapsed():
    from kvr_rapid_fire.broker_journal import attach_campaign_metadata

    positions = [{"position_id": 9011, "status": "CLOSED"}]
    deals = [
        {"order": 301, "position_id": 9011},
        {"order": 302, "position_id": 9011},
    ]
    base = {
        "event": "ORDER_SUBMITTED",
        "campaign_id": "CAMPAIGN-CONTEXT",
        "signal_bar_time": 400,
        "requested_volume": 0.1,
        "signal_stop_loss": 1990.0,
        "signal_take_profit": 2020.0,
        "signal_trigger_price": 2001.0,
        "signal_atr": 5.0,
        "signal_score": 0.8,
        "signal_regime": "TREND",
        "signal_spread": 0.2,
        "signal_spread_atr_fraction": 0.04,
    }
    events = [
        {**base, "ticket": 301, "signal_reference_price": 2000.0},
        {**base, "ticket": 302, "signal_reference_price": 2001.0},
    ]

    result = attach_campaign_metadata(positions, deals, events)

    assert result[0]["campaign_link_status"] == "MATCHED"
    assert result[0]["signal_context_status"] == "CONFLICT"
    assert result[0]["signal_reference_price"] is None


def test_campaign_signal_context_is_partial_when_order_metadata_is_missing():
    from kvr_rapid_fire.broker_journal import attach_campaign_metadata

    result = attach_campaign_metadata(
        [{"position_id": 9021, "status": "CLOSED"}],
        [{"order": 401, "position_id": 9021}],
        [{
            "event": "ORDER_SUBMITTED",
            "ticket": 401,
            "campaign_id": "CAMPAIGN-PARTIAL",
            "signal_bar_time": 500,
            "signal_reference_price": 2000.0,
        }],
    )

    assert result[0]["campaign_link_status"] == "MATCHED"
    assert result[0]["signal_context_status"] == "PARTIAL"
    assert result[0]["requested_volume_total"] is None


def test_closed_position_summary_excludes_open_and_review_positions():
    from kvr_rapid_fire.broker_journal import summarize_closed_positions

    positions = [
        {
            "position_id": 1, "status": "CLOSED", "requires_review": False,
            "realized_net_pnl": 12.0, "entry_time": 100, "close_time": 200,
            "symbol": "XAUUSD", "direction": "BUY", "signal_regime": "TREND",
        },
        {
            "position_id": 2, "status": "CLOSED", "requires_review": False,
            "realized_net_pnl": -4.0, "entry_time": 300, "close_time": 500,
            "symbol": "XAUUSD", "direction": "SELL", "signal_regime": "RANGE",
        },
        {
            "position_id": 3, "status": "CLOSED", "requires_review": False,
            "realized_net_pnl": 0.0, "entry_time": 600, "close_time": 900,
            "symbol": "EURUSD", "direction": "BUY", "signal_regime": "RANGE",
        },
        {
            "position_id": 4, "status": "OPEN", "requires_review": False,
            "realized_net_pnl": 50.0, "symbol": "XAUUSD",
        },
        {
            "position_id": 5, "status": "CLOSED", "requires_review": True,
            "realized_net_pnl": 100.0, "symbol": "XAUUSD",
        },
    ]

    summary = summarize_closed_positions(positions)

    assert summary["position_count"] == 3
    assert summary["win_count"] == 1
    assert summary["loss_count"] == 1
    assert summary["breakeven_count"] == 1
    assert summary["win_rate"] == 1 / 3
    assert summary["gross_profit"] == 12.0
    assert summary["gross_loss"] == 4.0
    assert summary["profit_factor"] == 3.0
    assert summary["average_net_pnl"] == round(8 / 3, 8)
    assert summary["median_holding_seconds"] == 200
    assert {row["key"] for row in summary["by_symbol"]} == {"XAUUSD", "EURUSD"}
    assert {row["key"] for row in summary["by_direction"]} == {"BUY", "SELL"}
    assert "do not validate" in summary["interpretation"]


def test_closed_position_summary_handles_empty_sample_without_fake_zero_metrics():
    from kvr_rapid_fire.broker_journal import summarize_closed_positions

    summary = summarize_closed_positions([])

    assert summary["position_count"] == 0
    assert summary["win_rate"] is None
    assert summary["profit_factor"] is None
    assert summary["average_net_pnl"] is None
    assert summary["median_net_pnl"] is None
    assert summary["by_symbol"] == []
