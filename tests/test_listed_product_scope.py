from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from bxk_app import broker_tastytrade
from bxk_app.brokers import tastytrade
from bxk_app.product_scope import listed_underlying_symbol
from bxk_app.routes.market import router as market_router


@pytest.mark.parametrize("raw, expected", [(" $spx ", "SPX"), ("QQQ", "QQQ"), ("brk.b", "BRK.B")])
def test_listed_underlyings_keep_existing_discovery(raw, expected):
    assert listed_underlying_symbol(raw) == expected


@pytest.mark.parametrize("raw", ["/ES", "./ESZ26", "ES=F", "BTC/USD", "SPX/../futures", "SWAP:USD", "ＱＱＱ"])
@pytest.mark.parametrize("endpoint", ["underlying-discovery", "underlying-analysis"])
def test_market_routes_reject_nonlisted_product_syntax_before_provider(monkeypatch, raw, endpoint):
    def unexpected(*args, **kwargs):
        pytest.fail("Unsupported input should not reach the broker.")

    monkeypatch.setattr(broker_tastytrade.tastytrade_api, "headers", unexpected)
    monkeypatch.setattr(broker_tastytrade.tastytrade_api, "get_equity_quote", unexpected)
    monkeypatch.setattr(broker_tastytrade.tastytrade_api, "get_index_quote", unexpected)
    api = FastAPI()
    api.include_router(market_router)
    response = TestClient(api).get(f"/api/{endpoint}", params={"symbol": raw})
    assert response.status_code == 400
    assert "listed securities options" in response.json()["detail"]


@pytest.mark.parametrize("root, metadata, accepted", [
    ("SPXW", {}, True),
    ("QQQ", {"instrument-type": "Equity Option"}, True),
    ("ES", {"instrument-type": "Future Option"}, False),
    ("FOO", {"instrument_type": "Event Contract"}, False),
    ("FOO", {"underlyingInstrumentType": "Swap"}, False),
    ("/ES", {}, False),
])
def test_broker_listed_chain_boundary(monkeypatch, root, metadata, accepted):
    api = broker_tastytrade.TastytradeAPI()
    monkeypatch.setattr(api, "headers", lambda: {"Accept": "application/json"})
    data = {"items": [{"root-symbol": root, **metadata}]}
    seen = []

    def get(url, **kwargs):
        seen.append(url)
        return SimpleNamespace(status_code=200, json=lambda: {"data": data})

    monkeypatch.setattr(broker_tastytrade.requests, "get", get)
    assert api.get_nested_option_chain("SPX") == (data if accepted else None)
    assert seen[0].endswith("/option-chains/SPX/nested")


def opening_order(symbol, **metadata):
    return {"symbol": "SPX", "quantity": 1, "limit_price": 1.00,
            "legs": [{"symbol": symbol, "action": "SELL", **metadata}]}


@pytest.mark.parametrize("symbol", ["SPX   261218P07200000", "SPXW  261218C07200000"])
def test_supported_spx_contract_has_original_payload(symbol):
    payload = tastytrade.TastytradeBroker().build_dry_run_payload(opening_order(symbol))
    assert payload["legs"] == [{"instrument-type": "Equity Option", "symbol": symbol,
                                "quantity": 1, "action": "Sell to Open"}]


@pytest.mark.parametrize("symbol, metadata", [
    ("/ESZ6", {}),
    ("./ESZ26C7200", {}),
    ("ES    261218P07200000", {}),
    ("QQQ   261218C00720000", {}),
    ("SPXW  261218C07200000", {"instrument-type": "Future Option"}),
    ("SPXW  261218C07200000", {"instrument_type": "Swap"}),
    ("SPXW  261218C07200000", {"instrumentType": "Event Contract"}),
    ("SPXW  263218C07200000", {}),
])
def test_unsupported_order_contract_never_reaches_broker(monkeypatch, symbol, metadata):
    # Exercise both production adapter entry points, with all I/O stubbed.
    monkeypatch.setattr(tastytrade, "BXK_LIVE_TRADING_ENABLED", True)
    broker = tastytrade.TastytradeBroker(live_trading_enabled=True)
    monkeypatch.setattr(broker, "_request", lambda *args, **kwargs: pytest.fail("Unexpected broker call"))
    order = opening_order(symbol, **metadata)
    assert broker.dry_run_order(order, account_number="FAKE1234") is None
    assert broker.last_error
    assert broker.submit_live_order(order, account_number="FAKE1234") is None
    assert broker.last_error
