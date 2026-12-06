from __future__ import annotations

from types import SimpleNamespace

import pytest

from kvr_rapid_fire.mt5.adapter import MT5Adapter

_DEFAULT_SYMBOL_INFO = object()


class FakeMT5:
    TIMEFRAME_M1 = 1
    TIMEFRAME_M5 = 5
    TIMEFRAME_M15 = 15
    COPY_TICKS_ALL = 0
    ACCOUNT_TRADE_MODE_DEMO = 0
    POSITION_TYPE_BUY = 0
    POSITION_TYPE_SELL = 1
    TRADE_ACTION_SLTP = 6
    TRADE_ACTION_DEAL = 1
    TRADE_RETCODE_DONE = 10009
    TRADE_RETCODE_DONE_PARTIAL = 10010
    TRADE_RETCODE_PLACED = 10008
    ORDER_TYPE_BUY = 0
    ORDER_TYPE_SELL = 1
    ORDER_TIME_GTC = 0
    ORDER_FILLING_IOC = 1
    ORDER_FILLING_FOK = 0
    ORDER_FILLING_RETURN = 2
    SYMBOL_FILLING_IOC = 2
    SYMBOL_FILLING_FOK = 1

    def __init__(self, positions=None, symbol_info=_DEFAULT_SYMBOL_INFO):
        self.rows = list(positions) if positions is not None else []
        self.info = symbol_info if symbol_info is not _DEFAULT_SYMBOL_INFO else SimpleNamespace(
            visible=True, point=0.01, trade_tick_size=0.01, digits=2,
            trade_stops_level=1, trade_freeze_level=1,
        )
        self.tick = SimpleNamespace(bid=2.00, ask=2.01)
        self.sent = []
        self.checks = []
        self.rate_requests = []

    def account_info(self):
        return SimpleNamespace(
            login=1, server="Deriv-Demo", company="Deriv", currency="USD",
            balance=100.0, equity=100.0, trade_mode=0,
        )

    def copy_rates_from_pos(self, symbol, timeframe, start_pos, count):
        self.rate_requests.append((symbol, timeframe, start_pos, count))
        return [{
            "time": 1_700_000_000, "open": 10.0, "high": 11.0,
            "low": 9.0, "close": 10.5, "tick_volume": 100,
            "spread": 2, "real_volume": 0,
        }]

    def positions_get(self, ticket=None):
        if ticket is None:
            return tuple(self.rows)
        return tuple(row for row in self.rows if row.ticket == ticket)

    def symbol_info(self, symbol):
        return self.info

    def symbol_info_tick(self, symbol):
        return self.tick

    def order_check(self, request):
        self.checks.append(request)
        return SimpleNamespace(retcode=0, comment="ok")

    def order_send(self, request):
        self.sent.append(request)
        return SimpleNamespace(
            retcode=self.TRADE_RETCODE_DONE, comment="done",
            order=123, deal=456, volume=request.get("volume", 0.0), price=request.get("price", 0.0),
        )

    def order_calc_profit(self, order_type, symbol, volume, entry, exit_price):
        return -1.0

    def last_error(self):
        return (0, "ok")


def make_position(**overrides):
    values = {
        "ticket": 77, "symbol": "EURUSD", "type": FakeMT5.POSITION_TYPE_BUY,
        "magic": 26112901, "sl": 1.00, "tp": 1.80,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def make_adapter(rows=None, info=_DEFAULT_SYMBOL_INFO):
    adapter = MT5Adapter()
    adapter._mt5 = FakeMT5(rows if rows is not None else [make_position()], info)
    adapter._connected = True
    return adapter


def modify(adapter, **overrides):
    arguments = {
        "ticket": 77, "symbol": "EURUSD", "direction": "BUY",
        "stop_loss": 1.50, "take_profit": 9.99, "current_stop": 1.00,
        "magic": 26112901,
    }
    arguments.update(overrides)
    return adapter.modify_position_stop(**arguments)


@pytest.mark.parametrize("rows", [[], [make_position(), make_position()]])
def test_stop_modification_rejects_missing_or_ambiguous_ticket(rows):
    adapter = make_adapter(rows)
    result = modify(adapter)
    assert result == {
        "success": False, "error": "POSITION_TICKET_NOT_FOUND_OR_AMBIGUOUS"
    }
    assert adapter._mt5.sent == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"magic": 999},
        {"symbol": "XAUUSD"},
        {"type": FakeMT5.POSITION_TYPE_SELL},
    ],
)
def test_stop_modification_rejects_foreign_or_mismatched_position(overrides):
    adapter = make_adapter([make_position(**overrides)])
    result = modify(adapter)
    assert result["success"] is False
    assert result["error"] == "POSITION_OWNERSHIP_OR_IDENTITY_MISMATCH"
    assert adapter._mt5.sent == []


def test_stop_modification_rejects_unknown_broker_position_type():
    adapter = make_adapter([make_position(type=99)])
    result = modify(adapter)
    assert result["success"] is False
    assert result["error"] == "POSITION_OWNERSHIP_OR_IDENTITY_MISMATCH"
    assert adapter._mt5.sent == []


def test_stop_modification_rejects_stale_snapshot_stop():
    adapter = make_adapter([make_position(sl=0.90)])
    result = modify(adapter)
    assert result["success"] is False
    assert result["error"] == "POSITION_STOP_CHANGED_SINCE_SNAPSHOT"
    assert adapter._mt5.sent == []


@pytest.mark.parametrize(
    "info",
    [
        None,
        SimpleNamespace(visible=True, point=0.0),
    ],
)
def test_stop_modification_rejects_unusable_symbol_point(info):
    adapter = make_adapter([make_position()], info)
    result = modify(adapter)
    assert result["success"] is False
    assert result["error"] == "SYMBOL_OR_TICK_UNAVAILABLE"
    assert adapter._mt5.sent == []


def test_stop_modification_preserves_live_tp_after_ownership_recheck():
    adapter = make_adapter([make_position(tp=1.80)])
    result = modify(adapter)

    assert result == {"success": True, "ticket": 77, "stop_loss": 1.50}
    assert len(adapter._mt5.sent) == 1
    assert adapter._mt5.sent[0]["tp"] == 1.80
    assert adapter._mt5.sent[0]["sl"] == 1.50


def test_deal_history_normalizes_costs_and_position_identity():
    from types import SimpleNamespace

    row = SimpleNamespace(
        ticket=501, order=502, position_id=503, time=1_700_000_000,
        time_msc=1_700_000_000_123, type=1, entry=1, magic=26112901,
        symbol="XAUUSD", volume=0.01, price=2000.0, profit=8.0,
        commission=-0.2, swap=-0.1, fee=-0.05, comment="KVR-M2-DEMO",
    )
    adapter = make_adapter()
    adapter._mt5.history_deals_get = lambda start, end: (row,)

    deals = adapter.deal_history(days=30)

    assert deals == [{
        "ticket": 501, "order": 502, "position_id": 503,
        "time": 1_700_000_000, "time_msc": 1_700_000_000_123,
        "type": 1, "type_name": "SELL", "entry": 1, "entry_name": "OUT",
        "magic": 26112901, "symbol": "XAUUSD",
        "volume": 0.01, "price": 2000.0, "profit": 8.0,
        "commission": -0.2, "swap": -0.1, "fee": -0.05,
        "comment": "KVR-M2-DEMO",
    }]



def test_market_order_partial_fill_is_reported_as_accepted_not_retried():
    adapter = make_adapter()
    sent_requests = []

    def partial_order_send(request):
        sent_requests.append(request)
        return SimpleNamespace(
            retcode=FakeMT5.TRADE_RETCODE_DONE_PARTIAL,
            comment="partially filled",
            order=123,
            deal=456,
            volume=0.005,
            price=2.01,
        )

    adapter._mt5.order_send = partial_order_send

    result = adapter.submit_market_order(
        symbol="EURUSD", direction="BUY", volume=0.01,
        stop_loss=1.90, take_profit=2.20, magic=26112901, max_risk=4.0,
    )

    assert result["success"] is True
    assert result["partial_fill"] is True
    assert sent_requests[0]["sl"] == 1.90
    assert result["filled_volume"] == 0.005
    assert result["fill_price"] == 2.01
    assert result["retcode"] == FakeMT5.TRADE_RETCODE_DONE_PARTIAL


def test_adapter_rejects_switch_to_a_different_demo_account_after_startup():
    adapter = make_adapter()
    initial = adapter.account_snapshot()
    assert initial["login"] == 1
    assert initial["server"] == "Deriv-Demo"

    adapter._mt5.account_info = lambda: SimpleNamespace(
        login=2, server="Deriv-Demo", company="Deriv", currency="USD",
        balance=100.0, equity=100.0, trade_mode=FakeMT5.ACCOUNT_TRADE_MODE_DEMO,
    )

    with pytest.raises(RuntimeError, match="account identity changed"):
        adapter.account_snapshot()

    with pytest.raises(RuntimeError, match="account identity changed"):
        adapter.submit_market_order(
            symbol="EURUSD", direction="BUY", volume=0.01,
            stop_loss=1.90, take_profit=2.20, magic=26112901, max_risk=4.0,
        )
    assert adapter._mt5.sent == []


@pytest.mark.parametrize(
    ("method_name", "timeframe", "count"),
    [("m1_rates", 1, 300), ("m5_rates", 5, 200), ("m15_rates", 15, 200)],
)
def test_adapter_timeframe_rates_request_closed_bars(method_name, timeframe, count):
    adapter = make_adapter()
    bars = getattr(adapter, method_name)("XAUUSD")
    assert adapter._mt5.rate_requests == [("XAUUSD", timeframe, 1, count)]
    assert bars == [{
        "time": 1_700_000_000, "open": 10.0, "high": 11.0,
        "low": 9.0, "close": 10.5, "tick_volume": 100,
        "spread": 2, "real_volume": 0,
    }]


def test_adapter_rejects_unsupported_timeframe():
    adapter = make_adapter()
    with pytest.raises(ValueError, match="Unsupported timeframe"):
        adapter.rates("XAUUSD", "H1", 100)



def test_adapter_ticks_from_returns_normalized_chronological_ticks_with_utc_cursor():
    adapter = make_adapter()
    rows = [
        {
            "time": 1_700_000_001, "time_msc": 1_700_000_001_200,
            "bid": 1.1, "ask": 1.2, "last": 1.15, "volume": 2,
            "volume_real": 0.0, "flags": 6,
        },
        {
            "time": 1_700_000_001, "time_msc": 1_700_000_001_100,
            "bid": 1.0, "ask": 1.1, "last": 1.05, "volume": 1,
            "volume_real": 0.0, "flags": 3,
        },
    ]
    requests = []
    adapter._mt5.copy_ticks_from = lambda symbol, date_from, count, flags: (
        requests.append((symbol, date_from, count, flags)) or rows
    )

    ticks = adapter.ticks_from("XAUUSD", 1_700_000_001_987, count=500)

    assert len(requests) == 1
    symbol, date_from, count, flags = requests[0]
    assert symbol == "XAUUSD"
    assert date_from.tzinfo is not None and date_from.utcoffset().total_seconds() == 0
    assert int(date_from.timestamp()) == 1_700_000_001
    assert date_from.microsecond == 987_000
    assert count == 500
    assert flags == FakeMT5.COPY_TICKS_ALL
    assert [item["time_msc"] for item in ticks] == [
        1_700_000_001_100, 1_700_000_001_200,
    ]
    assert ticks[0]["flags"] == 3
    assert ticks[1]["bid"] == 1.1


@pytest.mark.parametrize(
    ("symbol", "since_time_msc", "count", "message"),
    [
        ("", 1_700_000_000_000, 10, "symbol"),
        ("XAUUSD", 0, 10, "positive"),
        ("XAUUSD", 1_700_000_000_000, 0, "between"),
        ("XAUUSD", 1_700_000_000_000, 20_001, "between"),
    ],
)
def test_adapter_rejects_invalid_tick_history_requests(
    symbol, since_time_msc, count, message,
):
    adapter = make_adapter()
    with pytest.raises(ValueError, match=message):
        adapter.ticks_from(symbol, since_time_msc, count)


def test_adapter_reports_tick_history_error():
    adapter = make_adapter()
    adapter._mt5.copy_ticks_from = lambda *args: None
    with pytest.raises(RuntimeError, match="tick history failed"):
        adapter.ticks_from("XAUUSD", 1_700_000_000_000)


def test_adapter_reports_malformed_tick_history_row():
    adapter = make_adapter()
    adapter._mt5.copy_ticks_from = lambda *args: [{"time_msc": 1}]
    with pytest.raises(RuntimeError, match="malformed tick history"):
        adapter.ticks_from("XAUUSD", 1_700_000_000_000)
