from types import SimpleNamespace

import bxk_app.services.scanner_service as scanner


def test_auto_falls_back_to_next_approved_strategy_when_top_candidate_fails(monkeypatch):
    monkeypatch.setattr(scanner, "run_trade_quality", lambda: {"score": 80, "trend": "BULL", "vix_state": "IDEAL"})
    monkeypatch.setattr(
        scanner,
        "rank_strategies",
        lambda *args: [
            {"name": "Iron Condor", "status": "APPROVED", "score": 95},
            {"name": "Bull Put Credit Spread", "status": "APPROVED", "score": 85},
            {"name": "Bear Call Credit Spread", "status": "CAUTION", "score": 50},
        ],
    )

    calls = []
    def unavailable_condor(**kwargs):
        calls.append(("Iron Condor", kwargs))
        return {"status": "NO TRADE", "best_trade": None, "reason": "No fresh condor quotes."}

    def available_bull_put(**kwargs):
        calls.append(("Bull Put Credit Spread", kwargs))
        trade = {
            "strategy": "Bull Put Credit Spread",
            "final_decision": "TRADE",
            "market_permission": "TRADE",
        }
        return {"status": "READY", "best_trade": trade}

    monkeypatch.setattr(scanner, "build_best_trade", unavailable_condor)
    monkeypatch.setattr(scanner, "build_best_bull_put", available_bull_put)
    monkeypatch.setattr(
        scanner,
        "build_best_bear_call",
        lambda **kwargs: {"status": "NO TRADE", "best_trade": None},
    )
    monkeypatch.setattr(
        "bxk_app.option_scanner.get_spx_expiration_status",
        lambda dte: {"chain_available": True, "exact_available": True},
    )
    monkeypatch.setattr(
        "bxk_app.debit_strategies.credit_preview_metadata",
        lambda trade: trade,
    )
    monkeypatch.setattr(
        "bxk_app.strategy_ranker.rank_strategies_v2",
        lambda *args, **kwargs: [],
    )
    monkeypatch.setattr(
        "bxk_app.market_data.market_data",
        SimpleNamespace(spx=7600, condor_stability={}),
    )

    result = scanner.get_best_trade(
        strategy="auto",
        dte=1,
        wing_width=15,
        contracts=2,
    )

    assert result["best_trade"]["strategy"] == "Bull Put Credit Spread"
    assert [name for name, _ in calls] == ["Iron Condor", "Bull Put Credit Spread"]
    assert all(kwargs["days_to_expiration"] == 1 for _, kwargs in calls)
    assert all(kwargs["wing_width"] == 15 for _, kwargs in calls)
    assert all(kwargs["min_credit"] == 1.00 for _, kwargs in calls)
