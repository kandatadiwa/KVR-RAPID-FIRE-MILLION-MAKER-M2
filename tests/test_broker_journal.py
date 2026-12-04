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
