from __future__ import annotations

from types import SimpleNamespace

from kvr_rapid_fire.mt5.adapter import MT5Adapter


class FakeMT5:
    ACCOUNT_TRADE_MODE_DEMO = 0
    ACCOUNT_TRADE_MODE_REAL = 1
    ORDER_TYPE_BUY = 0
    TRADE_ACTION_DEAL = 1
    SYMBOL_FILLING_IOC = 2
    ORDER_FILLING_IOC = 1
    ORDER_TIME_GTC = 0
    TRADE_RETCODE_DONE = 10009
    TRADE_RETCODE_PLACED = 10008

    def __init__(self, *, retcode=10009, deal=456, trade_mode=0):
        self.retcode = retcode
        self.deal = deal
        self.trade_mode = trade_mode
        self.request = None
        self.send_calls = 0

    def account_info(self):
        return SimpleNamespace(
            login=1, server="Demo", company="Broker", currency="USD",
            balance=100.0, equity=100.0, trade_mode=self.trade_mode,
        )

    def symbol_info(self, symbol):
        return SimpleNamespace(
            visible=True, digits=2, trade_tick_size=0.01, point=0.01,
            filling_mode=2,
        )

    def symbol_info_tick(self, symbol):
        return SimpleNamespace(ask=100.01, bid=100.00)

    def order_calc_profit(self, order_type, symbol, volume, entry, stop):
        return -0.5

    def order_check(self, request):
        self.request = request
        return SimpleNamespace(retcode=0, comment="check passed")

    def order_send(self, request):
        self.send_calls += 1
        return SimpleNamespace(
            retcode=self.retcode, order=123, deal=self.deal,
            comment="broker response", price=100.01,
        )

    def last_error(self):
        return (0, "ok")


def test_market_order_returns_broker_order_and_confirmed_deal_metadata():
    mt5 = FakeMT5()
    adapter = MT5Adapter()
    adapter._mt5 = mt5
    adapter._connected = True

    result = adapter.submit_market_order(
        symbol="EURUSD", direction="BUY", volume=0.01,
        stop_loss=99.50, take_profit=101.00, magic=26112901, max_risk=1.0,
    )

    assert result["success"] is True
    assert result["ticket"] == 123
    assert result["order_ticket"] == 123
    assert result["deal_ticket"] == 456
    assert result["retcode"] == 10009
    assert result["fill_confirmed"] is True
    assert result["broker_comment"] == "broker response"


def test_accepted_but_unfilled_order_is_not_reported_as_confirmed_fill():
    mt5 = FakeMT5(retcode=10008, deal=0)
    adapter = MT5Adapter()
    adapter._mt5 = mt5
    adapter._connected = True

    result = adapter.submit_market_order(
        symbol="EURUSD", direction="BUY", volume=0.01,
        stop_loss=99.50, take_profit=101.00, magic=26112901, max_risk=1.0,
    )

    assert result["success"] is True
    assert result["retcode"] == 10008
    assert result["order_ticket"] == 123
    assert result["deal_ticket"] == 0
    assert result["fill_confirmed"] is False



def test_real_account_is_blocked_before_broker_order_send():
    mt5 = FakeMT5(trade_mode=FakeMT5.ACCOUNT_TRADE_MODE_REAL)
    adapter = MT5Adapter()
    adapter._mt5 = mt5
    adapter._connected = True

    try:
        adapter.submit_market_order(
            symbol="EURUSD", direction="BUY", volume=0.01,
            stop_loss=99.50, take_profit=101.00, magic=26112901, max_risk=1.0,
        )
    except RuntimeError as exc:
        assert "not DEMO" in str(exc)
    else:
        raise AssertionError("REAL account order submission must be blocked")

    assert mt5.send_calls == 0



def test_position_history_confirms_full_close_by_volume():
    class HistoryMT5(FakeMT5):
        DEAL_ENTRY_IN = 0
        DEAL_ENTRY_OUT = 1

        def history_deals_get(self, *, position=None, ticket=None):
            if ticket is not None:
                return [SimpleNamespace(position_id=77)]
            return [
                SimpleNamespace(
                    ticket=1, position_id=77, entry=0, volume=0.02,
                    profit=0.0, commission=0.0, swap=0.0,
                ),
                SimpleNamespace(
                    ticket=2, position_id=77, entry=1, volume=0.02,
                    profit=1.0, commission=0.0, swap=0.0,
                ),
            ]

    adapter = MT5Adapter()
    adapter._mt5 = HistoryMT5()
    adapter._connected = True

    assert adapter.position_id_for_deal(2) == 77
    assert adapter.position_is_fully_closed(77) is True


def test_position_history_does_not_mark_partial_close_as_flat():
    class HistoryMT5(FakeMT5):
        DEAL_ENTRY_IN = 0
        DEAL_ENTRY_OUT = 1

        def history_deals_get(self, *, position=None, ticket=None):
            if ticket is not None:
                return [SimpleNamespace(position_id=77)]
            return [
                SimpleNamespace(
                    ticket=1, position_id=77, entry=0, volume=0.02,
                    profit=0.0, commission=0.0, swap=0.0,
                ),
                SimpleNamespace(
                    ticket=2, position_id=77, entry=1, volume=0.01,
                    profit=0.5, commission=0.0, swap=0.0,
                ),
            ]

    adapter = MT5Adapter()
    adapter._mt5 = HistoryMT5()
    adapter._connected = True

    assert adapter.position_is_fully_closed(77) is False



def test_position_reversal_is_not_mistaken_for_a_flat_basket():
    class ReversalHistoryMT5(FakeMT5):
        DEAL_ENTRY_IN = 0
        DEAL_ENTRY_OUT = 1
        DEAL_ENTRY_INOUT = 2

        def history_deals_get(self, *, position=None, ticket=None):
            if ticket is not None:
                return [SimpleNamespace(position_id=77)]
            return [
                SimpleNamespace(
                    ticket=1, position_id=77, entry=0, volume=0.02,
                    profit=0.0, commission=0.0, swap=0.0,
                ),
                SimpleNamespace(
                    ticket=2, position_id=77, entry=2, volume=0.03,
                    profit=0.5, commission=0.0, swap=0.0,
                ),
            ]

    adapter = MT5Adapter()
    adapter._mt5 = ReversalHistoryMT5()
    adapter._connected = True

    assert adapter.position_is_fully_closed(77) is False
