from __future__ import annotations

from types import SimpleNamespace

from kvr_rapid_fire.mt5.adapter import MT5Adapter


class FakeMT5:
    ACCOUNT_TRADE_MODE_DEMO = 0
    ORDER_TYPE_BUY = 0
    TRADE_ACTION_DEAL = 1
    SYMBOL_FILLING_IOC = 2
    ORDER_FILLING_IOC = 1
    ORDER_TIME_GTC = 0
    TRADE_RETCODE_DONE = 10009
    TRADE_RETCODE_PLACED = 10008

    def __init__(self, *, retcode=10009, deal=456):
        self.retcode = retcode
        self.deal = deal
        self.request = None

    def account_info(self):
        return SimpleNamespace(
            login=1, server="Demo", company="Broker", currency="USD",
            balance=100.0, equity=100.0, trade_mode=0,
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
    assert mt5.request["comment"] == "KVR:EMA_TREND_PULLBACK_V1"


def test_positions_restore_engine_id_from_broker_position_comment():
    class PositionMT5(FakeMT5):
        DEAL_ENTRY_IN = 0
        POSITION_TYPE_BUY = 0

        def positions_get(self):
            return [
                SimpleNamespace(
                    ticket=10, identifier=10, symbol="EURUSD", type=0,
                    volume=0.01, time=1, price_open=100.0, sl=99.5, tp=101.0,
                    magic=26112901, profit=1.0, swap=0.0,
                    comment="KVR:EMA_TREND_PULLBACK_V1",
                ),
                SimpleNamespace(
                    ticket=11, identifier=11, symbol="XAUUSD", type=0,
                    volume=0.01, time=1, price_open=100.0, sl=99.5, tp=101.0,
                    magic=26112901, profit=1.0, swap=0.0,
                    comment="KVR-M2-DEMO",
                ),
            ]

        def history_deals_get(self, *, position):
            return [SimpleNamespace(
                ticket=100, entry=0, profit=0.0, commission=-0.01, swap=0.0
            )]

    mt5 = PositionMT5()
    adapter = MT5Adapter()
    adapter._mt5 = mt5
    adapter._connected = True

    positions = adapter.positions()

    assert positions[0]["engine_id"] == "EMA_TREND_PULLBACK_V1"
    assert positions[1]["engine_id"] == "UNATTRIBUTED_LEGACY"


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
