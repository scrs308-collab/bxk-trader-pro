from datetime import datetime, timezone

from bxk_app.brokers.tastytrade import broker
from bxk_app.overnight_baseline import (
    load_overnight_baseline,
)
from bxk_app.overnight_reference import (
    calculate_overnight_spx_reference,
    evaluate_future_quote_health,
)
from bxk_app.overnight_risk import (
    calculate_overnight_risk,
)
from bxk_app.overnight_carry_risk import (
    calculate_overnight_carry_risk,
)
from bxk_app.market_data import market_data
from bxk_app.market_engine import (
    calculate_expected_move,
)
from bxk_app.overnight_session import (
    get_spx_gth_session,
)
from bxk_app.services.position_service import (
    get_position_monitor,
)
from bxk_app.services.trade_journal_service import (
    record_overnight_carry_snapshot,
)


def _utc_now():
    return datetime.now(timezone.utc)


def _parse_datetime(value):
    text = str(value or "").strip()

    if not text:
        return None

    if text.endswith("Z"):
        text = text[:-1] + "+00:00"

    try:
        result = datetime.fromisoformat(text)
    except ValueError:
        return None

    if result.tzinfo is None:
        return None

    return result.astimezone(timezone.utc)


def _position_is_expired(
    position,
    *,
    as_of,
):
    """
    Return True only when the broker position has a
    trustworthy expiration timestamp at or before now.
    """

    if not isinstance(position, dict):
        return False

    expires_at = _parse_datetime(
        position.get("expires_at")
    )

    if expires_at is None:
        return False

    return expires_at <= as_of


def _safe_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _extract_position_fields(position):
    """
    Convert the existing position-summary payload
    into Overnight Risk Guard inputs.
    """

    if not isinstance(position, dict):
        return None

    required = {
        "long_put": position.get("buy_put"),
        "short_put": position.get("sell_put"),
        "short_call": position.get("sell_call"),
        "long_call": position.get("buy_call"),
        "quantity": position.get("quantity"),
        "opening_credit": position.get(
            "opening_credit"
        ),
        "dte": position.get("dte"),
    }

    if any(
        value is None
        for key, value in required.items()
        if key != "dte"
    ):
        return None

    return required


def _unavailable(
    reason_code,
    *,
    state="UNAVAILABLE",
    **extra,
):
    payload = {
        "available": False,
        "observation_only": True,
        "execution_authorized": False,
        "state": state,
        "reason_code": reason_code,
    }

    payload.update(extra)

    return payload




def _record_carry_learning(
    *,
    position,
    carry_risk,
    baseline,
    baseline_source,
    session,
    vix1d,
    vix,
    user_context=None,
):
    """
    Persist the frozen close-of-session carry evaluation
    for one broker-linked position.

    Failure here must never interfere with overnight
    monitoring.
    """
    if not isinstance(position, dict):
        return {
            "recorded": False,
            "changed": False,
            "reason_code":
                "POSITION_UNAVAILABLE",
        }

    if not position.get("broker_linked"):
        return {
            "recorded": False,
            "changed": False,
            "reason_code":
                "POSITION_NOT_BROKER_LINKED",
        }

    broker_order_id = str(
        position.get("broker_order_id")
        or ""
    ).strip()

    if not broker_order_id:
        return {
            "recorded": False,
            "changed": False,
            "reason_code":
                "BROKER_ORDER_ID_UNAVAILABLE",
        }

    if baseline_source != "STORED":
        return {
            "recorded": False,
            "changed": False,
            "reason_code":
                "STORED_BASELINE_REQUIRED",
        }

    if not isinstance(baseline, dict):
        return {
            "recorded": False,
            "changed": False,
            "reason_code":
                "BASELINE_UNAVAILABLE",
        }

    captured_at = _parse_datetime(
        baseline.get("captured_at")
    )

    if captured_at is None:
        return {
            "recorded": False,
            "changed": False,
            "reason_code":
                "BASELINE_CAPTURE_TIME_UNAVAILABLE",
        }

    if not isinstance(carry_risk, dict):
        return {
            "recorded": False,
            "changed": False,
            "reason_code":
                "CARRY_RISK_UNAVAILABLE",
        }

    snapshot = dict(carry_risk)

    # Preserve baseline provenance so future analysis
    # can distinguish exactly which close generated
    # this carry decision.
    snapshot["baseline_source"] = (
        baseline_source
    )
    snapshot["baseline_trading_date"] = (
        baseline.get("trading_date")
    )
    snapshot["baseline_captured_at"] = (
        baseline.get("captured_at")
    )

    monitoring_state = str(
        (session or {}).get(
            "monitoring_state"
        )
        or ""
    ).upper()

    held_overnight = (
        True
        if monitoring_state in {
            "GTH",
            "ES_ONLY",
            "OVERNIGHT",
        }
        else None
    )

    try:
        return record_overnight_carry_snapshot(
            broker_order_id=broker_order_id,
            carry_risk=snapshot,
            evaluated_at=captured_at,
            vix1d=vix1d,
            vix=vix,
            held_overnight=held_overnight,
            user_context=user_context,
        )
    except Exception:
        return {
            "recorded": False,
            "changed": False,
            "reason_code":
                "CARRY_JOURNAL_WRITE_FAILED",
            "broker_order_id":
                broker_order_id,
        }


def get_live_overnight_risk(
    *,
    prior_spx_close=None,
    es_anchor_price=None,
    broker_client=None,
    user_context=None,
):
    """
    Build one live observation-only overnight
    SPX iron-condor risk assessment.

    Normal operation automatically loads the
    synchronized RTH-close SPX / ES baseline.

    Manual prior_spx_close and es_anchor_price
    remain available for diagnostics.

    This service does NOT submit, modify,
    authorize, or cancel orders.
    """

    # -------------------------------------------------
    # Overnight monitoring session gate.
    #
    # SPX GTH begins at 8:15 PM ET, but ES futures
    # begin trading at 6:00 PM ET.  The Overnight
    # Risk Guard must therefore monitor ES during
    # the ES-only window without authorizing any
    # execution.
    #
    # Fall back to the historical "active" field so
    # older callers/tests remain fail-closed.
    # -------------------------------------------------

    session = get_spx_gth_session()

    monitoring_active = session.get(
        "overnight_monitoring_active",
        session.get("active", False),
    )

    if not monitoring_active:
        return _unavailable(
            "SPX_GTH_INACTIVE",
            state="INACTIVE",
            recommendation="NONE",
            session=session,
        )

    # -------------------------------------------------
    # Resolve baseline/reference inputs.
    # -------------------------------------------------

    manual_close = _safe_float(
        prior_spx_close
    )

    baseline = None
    baseline_source = "MANUAL"

    close = manual_close
    anchor = _safe_float(
        es_anchor_price
    )

    es_symbol = None
    active_contract = None

    if close is None:
        baseline = load_overnight_baseline()

        if not baseline:
            return _unavailable(
                "OVERNIGHT_BASELINE_UNAVAILABLE",
                session=session,
            )

        close = _safe_float(
            baseline.get("spx_close")
        )

        anchor = _safe_float(
            baseline.get(
                "es_anchor_price"
            )
        )

        es_symbol = str(
            baseline.get("es_symbol")
            or ""
        ).strip()

        if (
            close is None
            or close <= 0
            or anchor is None
            or anchor <= 0
            or not es_symbol
        ):
            return _unavailable(
                "OVERNIGHT_BASELINE_INVALID",
                session=session,
                baseline=baseline,
            )

        baseline_source = "STORED"

    elif close <= 0:
        return _unavailable(
            "PRIOR_SPX_CLOSE_UNAVAILABLE",
            session=session,
        )

    # -------------------------------------------------
    # Stored baseline:
    #
    # Use the SAME ES contract captured at RTH close.
    # This protects the proxy from futures rollover.
    # -------------------------------------------------

    if baseline_source == "STORED":
        quote_symbol = es_symbol

    else:
        active_contract = (
            broker.get_active_future("ES")
        )

        if not active_contract:
            return _unavailable(
                "ACTIVE_ES_CONTRACT_UNAVAILABLE",
                session=session,
                broker_error=broker.last_error,
            )

        quote_symbol = str(
            active_contract.get("symbol")
            or ""
        ).strip()

        if not quote_symbol:
            return _unavailable(
                "ACTIVE_ES_SYMBOL_UNAVAILABLE",
                session=session,
            )

    # -------------------------------------------------
    # Retrieve current ES quote.
    # -------------------------------------------------

    es_quote = broker.get_future_quote(
        quote_symbol
    )

    if not es_quote:
        return _unavailable(
            "ES_QUOTE_UNAVAILABLE",
            session=session,
            baseline=baseline,
            es_symbol=quote_symbol,
            broker_error=broker.last_error,
        )

    returned_symbol = str(
        es_quote.get("symbol")
        or ""
    ).strip()

    if (
        returned_symbol
        and returned_symbol.upper()
        != quote_symbol.upper()
    ):
        return _unavailable(
            "ES_QUOTE_SYMBOL_MISMATCH",
            session=session,
            baseline=baseline,
            requested_symbol=quote_symbol,
            returned_symbol=returned_symbol,
        )

    # -------------------------------------------------
    # Quote health gate.
    #
    # Never calculate overnight risk from stale or
    # explicitly halted ES market data.
    # -------------------------------------------------

    quote_health = evaluate_future_quote_health(
        quote=es_quote,
    )

    if not quote_health.get(
        "healthy",
        False,
    ):
        return _unavailable(
            quote_health.get(
                "reason_code",
                "ES_QUOTE_UNHEALTHY",
            ),
            session=session,
            baseline=baseline,
            es_symbol=quote_symbol,
            quote_health=quote_health,
        )

    # -------------------------------------------------
    # Calculate overnight SPX proxy.
    # -------------------------------------------------

    reference = (
        calculate_overnight_spx_reference(
            prior_spx_close=close,
            es_quote=es_quote,
            es_anchor_price=anchor,
        )
    )

    if not reference.get("available"):
        return _unavailable(
            "OVERNIGHT_REFERENCE_UNAVAILABLE",
            session=session,
            baseline=baseline,
            reference=reference,
        )

    # -------------------------------------------------
    # Retrieve actual open SPX condor(s).
    # -------------------------------------------------

    if (
        broker_client is None
        and user_context is None
    ):
        monitor = get_position_monitor()
    else:
        monitor = get_position_monitor(
            broker_client=broker_client,
            user_context=user_context,
        )

    positions = (
        monitor.get("positions")
        if isinstance(monitor, dict)
        else None
    ) or []

    if not positions:
        return _unavailable(
            "NO_OPEN_SPX_CONDOR",
            state="NO_POSITION",
            session=session,
            baseline=baseline,
            reference=reference,
        )

    results = []

    # -------------------------------------------------
    # Observation-only overnight carry context.
    #
    # Use the existing BXK one-trading-day expected-move
    # formula and the latest market-data volatility value.
    # Recalculate from the stored RTH SPX close so the
    # carry ratio is anchored to the same close used by
    # overnight monitoring.
    #
    # No extra broker calls are made here. If volatility
    # context has not been populated, carry risk simply
    # reports unavailable while normal overnight risk
    # continues unaffected.
    # -------------------------------------------------

    try:
        carry_vix1d = float(
            market_data.vix1d or 0.0
        )
    except (TypeError, ValueError):
        carry_vix1d = 0.0

    try:
        carry_vix = float(
            market_data.vix or 0.0
        )
    except (TypeError, ValueError):
        carry_vix = 0.0

    if carry_vix1d > 0:
        carry_volatility = carry_vix1d
        carry_expected_move_source = "VIX1D"
    elif carry_vix > 0:
        carry_volatility = carry_vix
        carry_expected_move_source = "VIX"
    else:
        carry_volatility = 0.0
        carry_expected_move_source = "NONE"

    try:
        carry_expected_move = (
            calculate_expected_move(
                float(close),
                carry_volatility,
            )
        )
    except (TypeError, ValueError):
        carry_expected_move = 0.0

    as_of = _utc_now()

    expired_position_count = 0
    active_candidate_count = 0

    for position in positions:
        if _position_is_expired(
            position,
            as_of=as_of,
        ):
            expired_position_count += 1
            continue

        active_candidate_count += 1

        fields = _extract_position_fields(
            position
        )

        if fields is None:
            continue

        risk = calculate_overnight_risk(
            reference_price=(
                reference["estimated_spx"]
            ),
            prior_close=close,
            long_put=fields["long_put"],
            short_put=fields["short_put"],
            short_call=fields["short_call"],
            long_call=fields["long_call"],
            quantity=fields["quantity"],
            opening_credit=fields[
                "opening_credit"
            ],
            reference_source=(
                reference[
                    "reference_source"
                ]
            ),
            market_status=session.get(
                "monitoring_state",
                (
                    "GTH"
                    if session.get("active", False)
                    else "ES_ONLY"
                ),
            ),
            dte=fields["dte"],
            timestamp=datetime.now().isoformat(
                timespec="seconds"
            ),
        )

        carry_risk = (
            calculate_overnight_carry_risk(
                spx_close=close,
                short_put=fields["short_put"],
                short_call=fields["short_call"],
                expected_move=carry_expected_move,
                expected_move_source=(
                    carry_expected_move_source
                ),
                dte=fields["dte"],
            )
        )

        carry_learning = (
            _record_carry_learning(
                position=position,
                carry_risk=carry_risk,
                baseline=baseline,
                baseline_source=(
                    baseline_source
                ),
                session=session,
                vix1d=carry_vix1d,
                vix=carry_vix,
                user_context=user_context,
            )
        )

        results.append(
            {
                "position": position,
                "risk": risk,
                "carry_risk": carry_risk,
                "carry_learning":
                    carry_learning,
            }
        )

    if not results:
        reason_code = (
            "NO_ACTIVE_SPX_CONDOR"
            if (
                expired_position_count > 0
                and active_candidate_count == 0
            )
            else "SUPPORTED_POSITION_UNAVAILABLE"
        )

        return _unavailable(
            reason_code,
            state="NO_POSITION",
            session=session,
            baseline=baseline,
            reference=reference,
            expired_position_count=
                expired_position_count,
        )

    # -------------------------------------------------
    # Roll multiple positions into one headline state.
    # -------------------------------------------------

    state_rank = {
        "GREEN": 0,
        "YELLOW": 1,
        "ORANGE": 2,
        "RED": 3,
        "CRITICAL": 4,
    }

    worst = max(
        results,
        key=lambda item: state_rank.get(
            item["risk"].get("state"),
            -1,
        ),
    )

    contract_metadata = {
        "symbol": quote_symbol,
        "selection_source": (
            "BASELINE"
            if baseline_source == "STORED"
            else "ACTIVE_MONTH"
        ),
    }

    if active_contract:
        contract_metadata.update(
            {
                "streamer_symbol":
                    active_contract.get(
                        "streamer-symbol"
                    ),
                "expiration_date":
                    active_contract.get(
                        "expiration-date"
                    ),
                "active_month":
                    active_contract.get(
                        "active-month"
                    ),
            }
        )

    return {
        "available": True,
        "observation_only": True,
        "execution_authorized": False,

        "state": worst[
            "risk"
        ].get("state"),

        "risk_label": worst["risk"].get("risk_label"),

        "recommendation": worst[
            "risk"
        ].get("recommendation"),

        "reason_code": worst[
            "risk"
        ].get("reason_code"),

        "session": session,

        "baseline_source":
            baseline_source,

        "baseline": baseline,

        "quote_health":
            quote_health,

        "reference": reference,

        "position_count":
            len(results),

        "expired_position_count":
            expired_position_count,

        "positions": results,

        "es_contract":
            contract_metadata,
    }
