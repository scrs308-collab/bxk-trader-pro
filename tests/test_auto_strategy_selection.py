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


def _prepare(monkeypatch, rankings, builders):
    import bxk_app.market_data as market_data_module

    monkeypatch.setattr(scanner, "run_trade_quality", lambda: {"score": 80, "trend": "BULL", "vix_state": "IDEAL"})
    monkeypatch.setattr(scanner, "rank_strategies", lambda *args: rankings)
    for name, function_name in [
        ("Iron Condor", "build_best_trade"),
        ("Bull Put Credit Spread", "build_best_bull_put"),
        ("Bear Call Credit Spread", "build_best_bear_call"),
    ]:
        monkeypatch.setattr(
            scanner,
            function_name,
            lambda _name=name, **kwargs: builders[_name](**kwargs),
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
        market_data_module,
        "market_data",
        SimpleNamespace(spx=7600, condor_stability={}),
    )


def _ready_trade(strategy, *, permission="TRADE", final_decision="TRADE"):
    return {
        "strategy": strategy,
        "final_decision": final_decision,
        "market_permission": permission,
    }


def test_auto_uses_rank_order_consistently_for_multiple_buildable_candidates(monkeypatch):
    rankings = [
        {"name": "Bull Put Credit Spread", "status": "APPROVED", "score": 91},
        {"name": "Iron Condor", "status": "APPROVED", "score": 84},
    ]
    calls = []
    def success(name):
        def build(**kwargs):
            calls.append(name)
            return {"status": "READY", "best_trade": _ready_trade(name)}
        return build
    _prepare(monkeypatch, rankings, {
        "Iron Condor": success("Iron Condor"),
        "Bull Put Credit Spread": success("Bull Put Credit Spread"),
        "Bear Call Credit Spread": success("Bear Call Credit Spread"),
    })

    for _ in range(3):
        result = scanner.get_best_trade(strategy="auto", dte=0, wing_width=10)
        assert result["best_trade"]["strategy"] == "Bull Put Credit Spread"

    assert calls == ["Bull Put Credit Spread"] * 3


def test_auto_stands_aside_with_each_candidate_failure_reason(monkeypatch):
    rankings = [
        {"name": "Iron Condor", "status": "APPROVED", "score": 95},
        {"name": "Bull Put Credit Spread", "status": "APPROVED", "score": 85},
    ]
    _prepare(monkeypatch, rankings, {
        "Iron Condor": lambda **kwargs: {
            "status": "NO TRADE", "best_trade": None,
            "reason": "Option quotes are missing or stale.",
        },
        "Bull Put Credit Spread": lambda **kwargs: {
            "status": "NO TRADE", "best_trade": None,
            "reason": "No spread meets the minimum credit.",
        },
        "Bear Call Credit Spread": lambda **kwargs: {
            "status": "NO TRADE", "best_trade": None,
        },
    })

    result = scanner.get_best_trade(strategy="auto", dte=1, wing_width=25)

    assert result["best_trade"] is None
    assert result["status"] == "NO TRADE"
    assert "Iron Condor: Option quotes are missing or stale." in result["reason"]
    assert "Bull Put Credit Spread: No spread meets the minimum credit." in result["reason"]
    assert [item["strategy"] for item in result["candidate_rejections"]] == [
        "Iron Condor", "Bull Put Credit Spread"
    ]


def test_manual_selection_does_not_fall_through_to_another_strategy(monkeypatch):
    calls = []
    _prepare(monkeypatch, [], {
        "Iron Condor": lambda **kwargs: calls.append("Iron Condor") or {"best_trade": None},
        "Bull Put Credit Spread": lambda **kwargs: calls.append("Bull Put Credit Spread") or {
            "status": "NO TRADE", "best_trade": None, "reason": "No valid spread."
        },
        "Bear Call Credit Spread": lambda **kwargs: calls.append("Bear Call Credit Spread") or {"best_trade": None},
    })

    result = scanner.get_best_trade(
        strategy="bull_put_credit_spread",
        dte=0,
        wing_width=10,
    )

    assert result["best_trade"] is None
    assert calls == ["Bull Put Credit Spread"]


def test_auto_does_not_bypass_mandatory_market_block(monkeypatch):
    calls = []
    _prepare(monkeypatch, [
        {"name": "Iron Condor", "status": "APPROVED", "score": 95},
        {"name": "Bull Put Credit Spread", "status": "APPROVED", "score": 85},
    ], {
        "Iron Condor": lambda **kwargs: calls.append("Iron Condor") or {
            "status": "READY",
            "best_trade": _ready_trade("Iron Condor", permission="WAIT"),
        },
        "Bull Put Credit Spread": lambda **kwargs: calls.append("Bull Put Credit Spread") or {
            "status": "READY", "best_trade": _ready_trade("Bull Put Credit Spread")
        },
        "Bear Call Credit Spread": lambda **kwargs: {"best_trade": None},
    })

    result = scanner.get_best_trade(strategy="auto", dte=1, wing_width=25)

    assert result["best_trade"] is None
    assert result["blocked_trade"]["market_permission"] == "WAIT"
    assert calls == ["Iron Condor"]


def test_manual_and_auto_keep_the_same_mandatory_market_block(monkeypatch):
    _prepare(monkeypatch, [
        {"name": "Iron Condor", "status": "APPROVED", "score": 95},
    ], {
        "Iron Condor": lambda **kwargs: {
            "status": "READY", "best_trade": _ready_trade("Iron Condor", permission="WAIT")
        },
        "Bull Put Credit Spread": lambda **kwargs: {"best_trade": None},
        "Bear Call Credit Spread": lambda **kwargs: {"best_trade": None},
    })

    auto_result = scanner.get_best_trade(strategy="auto", dte=1, wing_width=25)
    manual_result = scanner.get_best_trade(strategy="iron_condor", dte=1, wing_width=25)

    assert auto_result["best_trade"] is None
    assert manual_result["best_trade"] is None
    assert auto_result["blocked_trade"]["market_permission"] == "WAIT"
    assert manual_result["blocked_trade"]["market_permission"] == "WAIT"


def test_no_approved_candidates_explains_stand_aside(monkeypatch):
    _prepare(monkeypatch, [
        {"name": "Iron Condor", "status": "DENIED", "reason": "Market stability score is too low."},
        {"name": "Bull Put Credit Spread", "status": "CAUTION", "reason": "Directional confidence is insufficient."},
    ], {
        "Iron Condor": lambda **kwargs: {"best_trade": None},
        "Bull Put Credit Spread": lambda **kwargs: {"best_trade": None},
        "Bear Call Credit Spread": lambda **kwargs: {"best_trade": None},
    })

    result = scanner.get_best_trade(strategy="auto")

    assert result["best_trade"] is None
    assert "Market stability score is too low." in result["reason"]
    assert "Directional confidence is insufficient." in result["reason"]


def test_strategy_selector_stays_selected_and_is_sent_to_candidate_request():
    from pathlib import Path

    best_trade_source = Path("static/best-trade.js").read_text(encoding="utf-8")
    dashboard_source = Path("static/dashboard.js").read_text(encoding="utf-8")

    assert 'overrides.strategy ??' in best_trade_source
    assert 'strategySelector?.value ??' in best_trade_source
    assert 'strategy: selectedStrategy' in best_trade_source
    assert 'strategy?.value || "auto"' in dashboard_source
    assert 'savedSpxTradeControls.strategy' in dashboard_source
