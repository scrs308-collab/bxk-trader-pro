from bxk_app.live_option_engine import (
    calculate_iron_condor_credit,
)
from bxk_app.option_scanner import (
    generate_candidate_condors,
    normalize_candidate,
)
from bxk_app.scanner_engine import (
    find_best_iron_condor,
)
from bxk_app.scoring import run_trade_quality
from bxk_app.strategy_ranker import rank_strategies
from bxk_app.trade_builder import (
    build_best_bear_call,
    build_best_bull_put,
    build_best_trade,
)
from bxk_app.wing_optimizer import find_best_trade
from bxk_app.debit_strategies import DEBIT_NAMES, build_manual_debit


def safe_market_value(
    market,
    field_name,
    default=None,
):
    """
    Safely read a value from either an object or dictionary.
    """

    if isinstance(market, dict):
        return market.get(
            field_name,
            default,
        )

    return getattr(
        market,
        field_name,
        default,
    )


def get_test_wing_optimizer():
    trade = find_best_trade(
        spx_price=7535.54,
        expected_move=62.5,
    )

    return {
        "trade": trade,
    }


def get_test_scanner_engine():
    trade = find_best_iron_condor(
        spx_price=7535.54,
        expected_move=62.5,
        wing_width=25,
        days_to_expiration=1,
    )

    return {
        "trade": trade,
    }


def get_test_candidates():
    candidates = generate_candidate_condors(
        spx_price=7535.54,
        expected_move=62.5,
        wing_width=25,
        days_to_expiration=1,
    )

    return {
        "requested_dte": 1,
        "count": len(candidates),
        "selected_dte": (
            candidates[0]["sell_put"].get(
                "days_to_expiration"
            )
            if candidates
            else None
        ),
        "expiration_date": (
            candidates[0]["sell_put"].get(
                "expiration_date"
            )
            if candidates
            else None
        ),
        "first": (
            candidates[0]
            if candidates
            else None
        ),
        "last": (
            candidates[-1]
            if candidates
            else None
        ),
    }


def get_test_first_candidate_credit():
    raw_candidates = generate_candidate_condors(
        spx_price=7535.54,
        expected_move=62.5,
        wing_width=25,
        days_to_expiration=1,
    )

    if not raw_candidates:
        return {
            "error": "No candidates",
        }

    trade = normalize_candidate(
        raw_candidates[-1],
        spx_price=7535.54,
        expected_move=62.5,
    )

    credit = calculate_iron_condor_credit(
        trade
    )

    return {
        "trade": trade,
        "credit": credit,
    }


def get_test_candidate_grid():
    results = []

    for dte in [0, 1, 2, 3]:
        for wing in [5, 10, 20, 25]:
            candidates = generate_candidate_condors(
                spx_price=7535.54,
                expected_move=62.5,
                wing_width=wing,
                days_to_expiration=dte,
            )

            results.append(
                {
                    "dte": dte,
                    "wing": wing,
                    "count": len(
                        candidates
                    ),
                }
            )

    return {
        "results": results,
    }


def get_best_trade(
    strategy: str = "auto",
    dte: int = 1,
    wing_width: int = 25,
    contracts: int = 1,
    target_pop: int | None = None,
    selected_strikes=None,
    selected_expiration=None,
):
    if target_pop is not None and target_pop not in (70, 75, 80):
        raise ValueError("target_pop must be 70, 75, or 80")
    if target_pop is not None and strategy not in ("auto", "iron_condor"):
        return {
            "status": "UNSUPPORTED_POP_TARGET",
            "best_trade": None,
            "message": "POP targets currently apply to SPX iron condors only.",
        }
    market = run_trade_quality()

    if strategy in DEBIT_NAMES:
        result = (build_manual_debit(strategy, dte, wing_width,
                                     selected_strikes, selected_expiration)
                  if selected_strikes is not None else
                  build_manual_debit(strategy, dte, wing_width))
        result.update(requested_contracts=contracts, requested_strategy=strategy,
                      requested_dte=dte, requested_wing_width=wing_width)
        if result.get("best_trade"):
            from bxk_app.strategy_ranker import rank_strategies_v2, reverse_condor_playbook
            from bxk_app.market_data import market_data
            rankings = rank_strategies_v2(safe_market_value(market, "score", 0), safe_market_value(market, "vix_state", "UNKNOWN"), current_price=market_data.spx, condor_stability=market_data.condor_stability)
            item = next((r for r in rankings if r["name"] == DEBIT_NAMES[strategy]), {})
            trade = result["best_trade"]
            trade["market_playbook_status"] = item.get("status", "CAUTION")
            if strategy == "reverse_iron_condor":
                item = reverse_condor_playbook(market_data.condor_stability, trade)
                trade["structure_analysis"] = item
            trade["playbook_status"] = item.get("status", "CAUTION")
            trade["trade_quality_score"] = item.get("score")
            trade["confidence"] = item.get("confidence")
            trade["pop"] = None
            trade["pop_reason"] = "Not calculated: a debit-strategy probability model is not available. Credit-condor OTM estimates do not apply."
        return result

    auto_selection = strategy == "auto"
    if auto_selection:
        rankings = rank_strategies(
            safe_market_value(market, "score", 0),
            safe_market_value(market, "trend", "UNKNOWN"),
            safe_market_value(market, "vix_state", "UNKNOWN"),
        )
        supported_strategies = {
            "Iron Condor",
            "Bull Put Credit Spread",
            "Bear Call Credit Spread",
        }
        ranked_candidates = [
            item for item in rankings
            if item.get("name") in supported_strategies
        ]
        approved_strategies = [
            item for item in ranked_candidates
            if item.get("status") == "APPROVED"
        ]

        if not approved_strategies:
            rejections = [
                {
                    "strategy": item.get("name"),
                    "status": item.get("status", "DENIED"),
                    "reason": item.get("reason") or (
                        f"Strategy is {item.get('status', 'DENIED')} and is not eligible for Auto selection."
                    ),
                }
                for item in ranked_candidates
            ]
            reason = "No supported strategy met the Auto approval threshold."
            if rejections:
                reason += " " + " ".join(
                    f"{item['strategy']}: {item['reason']}"
                    for item in rejections
                )
            return {
                "status": "NO APPROVED STRATEGY",
                "best_trade": None,
                "reason": reason,
                "message": reason,
                "candidate_rejections": rejections,
                "requested_contracts": contracts,
                "requested_strategy": strategy,
                "requested_dte": dte,
                "requested_wing_width": wing_width,
                "requested_target_pop": target_pop,
            }

        if target_pop is not None:
            if any(item["name"] == "Iron Condor" for item in approved_strategies):
                candidate_strategies = ["Iron Condor"]
            else:
                reason = "Iron condors are not approved in the current market; the requested POP target cannot be applied."
                return {
                    "status": "NO APPROVED STRATEGY",
                    "best_trade": None,
                    "reason": reason,
                    "message": reason,
                    "candidate_rejections": [
                        {
                            "strategy": item.get("name"),
                            "status": item.get("status", "DENIED"),
                            "reason": item.get("reason") or "Not eligible for the requested iron-condor POP target.",
                        }
                        for item in ranked_candidates
                    ],
                    "requested_contracts": contracts,
                    "requested_strategy": strategy,
                    "requested_dte": dte,
                    "requested_wing_width": wing_width,
                    "requested_target_pop": target_pop,
                }
        else:
            # Keep the ranker's existing order; do not alter volatility scoring or weights.
            candidate_strategies = [
                item["name"] for item in approved_strategies
            ]
    elif strategy == "bull_put_credit_spread":
        candidate_strategies = ["Bull Put Credit Spread"]
    elif strategy == "bear_call_credit_spread":
        candidate_strategies = ["Bear Call Credit Spread"]
    else:
        candidate_strategies = ["Iron Condor"]

    candidate_rejections = []
    result = None
    for selected_strategy in candidate_strategies:
        if selected_strategy == "Bull Put Credit Spread":
            candidate_result = build_best_bull_put(
                wing_width=wing_width,
                days_to_expiration=dte,
                min_credit=1.00,
            )
        elif selected_strategy == "Bear Call Credit Spread":
            candidate_result = build_best_bear_call(
                wing_width=wing_width,
                days_to_expiration=dte,
                min_credit=1.00,
            )
        else:
            candidate_result = build_best_trade(
                wing_width=wing_width,
                days_to_expiration=dte,
                min_credit=1.00,
                target_pop=target_pop,
            )

        if not isinstance(candidate_result, dict):
            candidate_result = {
                "status": "NO TRADE",
                "best_trade": None,
            }
        result = candidate_result
        if result.get("best_trade"):
            # A built candidate still passes through the existing mandatory
            # market and execution checks below. Never fall through a risk block.
            break

        if auto_selection:
            detail = (
                result.get("reason")
                or result.get("message")
                or result.get("detail")
                or result.get("error")
                or result.get("status")
                or "No valid structure was returned."
            )
            candidate_rejections.append(
                {
                    "strategy": selected_strategy,
                    "status": result.get("status", "NO TRADE"),
                    "reason": str(detail),
                }
            )
            continue

        # Manual selection is a direct request and never switches strategies.
        break

    if auto_selection and result is not None and not result.get("best_trade"):
        reason = "No eligible Auto strategy produced a valid trade."
        if candidate_rejections:
            reason += " " + " ".join(
                f"{item['strategy']}: {item['reason']}"
                for item in candidate_rejections
            )
        result = {
            **result,
            "status": "NO TRADE",
            "best_trade": None,
            "reason": reason,
            "message": reason,
            "candidate_rejections": candidate_rejections,
        }

    if isinstance(result, dict):
        result["requested_contracts"] = contracts
        result["requested_strategy"] = strategy
        result["requested_dte"] = dte
        result["requested_wing_width"] = wing_width
        result["requested_target_pop"] = target_pop

        best_trade = result.get("best_trade")

        if not best_trade:
            from bxk_app.option_scanner import (
                get_spx_expiration_status,
            )

            expiration_status = (
                get_spx_expiration_status(dte)
            )

            if (
                expiration_status.get(
                    "chain_available"
                )
                and not expiration_status.get(
                    "exact_available"
                )
            ):
                next_dte = expiration_status.get(
                    "next_available_dte"
                )

                next_expiration = (
                    expiration_status.get(
                        "next_expiration"
                    )
                )

                if (
                    next_dte is not None
                    and next_expiration
                ):
                    message = (
                        f"{dte} DTE expiration unavailable. "
                        "Next listed expiration: "
                        f"{next_expiration} · "
                        f"{next_dte} DTE. "
                        "No substitution was made."
                    )
                else:
                    message = (
                        f"{dte} DTE expiration unavailable. "
                        "No later listed expiration is "
                        "currently available. "
                        "No substitution was made."
                    )

                result["status"] = "NO TRADE"
                result["reason_code"] = (
                    "EXACT_DTE_UNAVAILABLE"
                )
                result["reason"] = message
                result["message"] = message
                result["next_available_dte"] = (
                    next_dte
                )
                result["next_expiration"] = (
                    next_expiration
                )
                result["substitution_made"] = False


        if best_trade:
            from bxk_app.debit_strategies import credit_preview_metadata
            from bxk_app.strategy_ranker import rank_strategies_v2
            from bxk_app.market_data import market_data
            credit_preview_metadata(best_trade)
            current_rankings = rank_strategies_v2(safe_market_value(market, "score", 0), safe_market_value(market, "vix_state", "UNKNOWN"), current_price=market_data.spx, condor_stability=market_data.condor_stability)
            best_trade["playbook_status"] = next((r["status"] for r in current_rankings if r["name"] == best_trade.get("strategy", "").removeprefix("SPX ")), "CAUTION")
            final_decision = str(
                best_trade.get(
                    "final_decision",
                    "",
                )
            ).upper()

            market_permission = str(
                best_trade.get(
                    "market_permission",
                    "",
                )
            ).upper()

            if (
                final_decision == "NO TRADE"
                or market_permission == "WAIT"
            ):
                result["status"] = "NO TRADE"
                result["best_trade"] = None
                result["blocked_trade"] = best_trade
                result["message"] = (
                    "Trade blocked by market analysis."
                )

    return result
    
def get_best_bull_put():
    return build_best_bull_put(
        wing_width=25,
        days_to_expiration=1,
        min_credit=1.00,
    )


def get_best_bear_call():
    return build_best_bear_call(
        wing_width=25,
        days_to_expiration=1,
        min_credit=1.00,
    )


def get_strategy_rankings():
    market = run_trade_quality()

    return rank_strategies(
        safe_market_value(
            market,
            "score",
            0,
        ),
        safe_market_value(
            market,
            "trend",
            "UNKNOWN",
        ),
        safe_market_value(
            market,
            "vix_state",
            "UNKNOWN",
        ),
    )
