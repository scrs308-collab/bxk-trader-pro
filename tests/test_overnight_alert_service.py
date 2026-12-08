from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from bxk_app.db_models.overnight_alert_state import (
    OvernightAlertState,
)
from bxk_app.services.overnight_alert_service import (
    ALERT_SCOPE,
    process_overnight_risk,
)
import bxk_app.services.overnight_alert_service as service


def make_factory():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={
            "check_same_thread": False,
        },
        poolclass=StaticPool,
    )

    OvernightAlertState.__table__.create(
        engine
    )

    return sessionmaker(
        bind=engine,
        expire_on_commit=False,
    )


def payload(
    state,
    *,
    available=True,
    active=True,
):
    return {
        "available": available,
        "state": state,
        "recommendation": (
            "MONITOR"
            if state != "GREEN"
            else "HOLD"
        ),
        "reason_code": f"TEST_{state}",
        "position_count": (
            1 if available else 0
        ),
        "session": {
            "overnight_monitoring_active":
                active,
        },
        "positions": [
            {
                "position": {
                    "sell_put": 6000,
                    "sell_call": 6100,
                },
                "risk": {
                    "state": state,
                    "threatened_side": "PUT",
                },
            }
        ],
    }


def read_state(factory):
    with factory() as session:
        return session.get(
            OvernightAlertState,
            ALERT_SCOPE,
        )


def test_first_state_becomes_baseline():
    factory = make_factory()
    sent = []

    result = process_overnight_risk(
        payload("GREEN"),
        session_factory=factory,
        send_func=sent.append,
    )

    assert result["action"] == "BASELINE"
    assert sent == []
    assert read_state(factory).state == "GREEN"


def test_same_state_is_not_repeated():
    factory = make_factory()
    sent = []

    process_overnight_risk(
        payload("GREEN"),
        session_factory=factory,
        send_func=sent.append,
    )

    result = process_overnight_risk(
        payload("GREEN"),
        session_factory=factory,
        send_func=sent.append,
    )

    assert result["action"] == "UNCHANGED"
    assert sent == []


def test_yellow_and_orange_do_not_send_sms():
    factory = make_factory()
    sent = []

    for state in [
        "GREEN",
        "YELLOW",
        "ORANGE",
    ]:
        process_overnight_risk(
            payload(state),
            session_factory=factory,
            send_func=sent.append,
        )

    assert sent == []
    assert read_state(factory).state == "ORANGE"
    assert (
        read_state(factory).last_alerted_state
        is None
    )


def test_orange_to_red_sends_sms():
    factory = make_factory()
    sent = []

    for state in [
        "GREEN",
        "YELLOW",
        "ORANGE",
        "RED",
    ]:
        process_overnight_risk(
            payload(state),
            session_factory=factory,
            send_func=sent.append,
        )

    assert len(sent) == 1
    assert "ORANGE -> RED" in sent[0]
    assert (
        read_state(factory).last_alerted_state
        == "RED"
    )


def test_direct_green_to_red_sends_sms():
    factory = make_factory()
    sent = []

    process_overnight_risk(
        payload("GREEN"),
        session_factory=factory,
        send_func=sent.append,
    )

    result = process_overnight_risk(
        payload("RED"),
        session_factory=factory,
        send_func=sent.append,
    )

    assert result["action"] == "ALERTED"
    assert len(sent) == 1
    assert "GREEN -> RED" in sent[0]


def test_red_threshold_chatter_does_not_repeat_sms():
    factory = make_factory()
    sent = []

    process_overnight_risk(
        payload("GREEN"),
        session_factory=factory,
        send_func=sent.append,
    )

    process_overnight_risk(
        payload("RED"),
        session_factory=factory,
        send_func=sent.append,
    )

    process_overnight_risk(
        payload("ORANGE"),
        session_factory=factory,
        send_func=sent.append,
    )

    result = process_overnight_risk(
        payload("RED"),
        session_factory=factory,
        send_func=sent.append,
    )

    assert result["action"] == "STATE_UPDATED"
    assert len(sent) == 1


def test_critical_sends_one_additional_sms():
    factory = make_factory()
    sent = []

    process_overnight_risk(
        payload("GREEN"),
        session_factory=factory,
        send_func=sent.append,
    )

    process_overnight_risk(
        payload("RED"),
        session_factory=factory,
        send_func=sent.append,
    )

    process_overnight_risk(
        payload("CRITICAL"),
        session_factory=factory,
        send_func=sent.append,
    )

    assert len(sent) == 2
    assert "GREEN -> RED" in sent[0]
    assert "RED -> CRITICAL" in sent[1]


def test_intermediate_recovery_does_not_text():
    factory = make_factory()
    sent = []

    process_overnight_risk(
        payload("GREEN"),
        session_factory=factory,
        send_func=sent.append,
    )

    process_overnight_risk(
        payload("RED"),
        session_factory=factory,
        send_func=sent.append,
    )

    sent.clear()

    result = process_overnight_risk(
        payload("ORANGE"),
        session_factory=factory,
        send_func=sent.append,
    )

    assert result["action"] == "STATE_UPDATED"
    assert sent == []


def test_full_green_recovery_sends_one_sms():
    factory = make_factory()
    sent = []

    process_overnight_risk(
        payload("GREEN"),
        session_factory=factory,
        send_func=sent.append,
    )

    process_overnight_risk(
        payload("RED"),
        session_factory=factory,
        send_func=sent.append,
    )

    sent.clear()

    process_overnight_risk(
        payload("ORANGE"),
        session_factory=factory,
        send_func=sent.append,
    )

    result = process_overnight_risk(
        payload("GREEN"),
        session_factory=factory,
        send_func=sent.append,
    )

    assert result["action"] == "ALERTED"
    assert len(sent) == 1
    assert (
        "BXK OVERNIGHT RECOVERY"
        in sent[0]
    )


def test_yellow_to_green_does_not_send_recovery():
    factory = make_factory()
    sent = []

    process_overnight_risk(
        payload("YELLOW"),
        session_factory=factory,
        send_func=sent.append,
    )

    result = process_overnight_risk(
        payload("GREEN"),
        session_factory=factory,
        send_func=sent.append,
    )

    assert result["action"] == "STATE_UPDATED"
    assert sent == []


def test_session_reset_rearms_red_alert():
    factory = make_factory()
    sent = []

    process_overnight_risk(
        payload("GREEN"),
        session_factory=factory,
        send_func=sent.append,
    )

    process_overnight_risk(
        payload("RED"),
        session_factory=factory,
        send_func=sent.append,
    )

    assert len(sent) == 1

    result = process_overnight_risk(
        payload(
            "GREEN",
            active=False,
        ),
        session_factory=factory,
        send_func=sent.append,
    )

    assert result["action"] == "IDLE"

    stored = read_state(factory)

    assert stored.state is None
    assert stored.last_alerted_state is None

    sent.clear()

    process_overnight_risk(
        payload("GREEN"),
        session_factory=factory,
        send_func=sent.append,
    )

    result = process_overnight_risk(
        payload("RED"),
        session_factory=factory,
        send_func=sent.append,
    )

    assert result["action"] == "ALERTED"
    assert len(sent) == 1


def test_failed_red_sms_is_retried():
    factory = make_factory()

    process_overnight_risk(
        payload("GREEN"),
        session_factory=factory,
        send_func=lambda message: None,
    )

    def fail(message):
        raise RuntimeError(
            "simulated SMS failure"
        )

    try:
        process_overnight_risk(
            payload("RED"),
            session_factory=factory,
            send_func=fail,
        )
    except RuntimeError:
        pass
    else:
        raise AssertionError(
            "Expected SMS failure."
        )

    assert read_state(factory).state == "GREEN"

    sent = []

    result = process_overnight_risk(
        payload("RED"),
        session_factory=factory,
        send_func=sent.append,
    )

    assert result["action"] == "ALERTED"
    assert len(sent) == 1


def test_temporary_unavailable_preserves_red_alert():
    factory = make_factory()
    sent = []

    process_overnight_risk(
        payload("GREEN"),
        session_factory=factory,
        send_func=sent.append,
    )

    unavailable = payload(
        None,
        available=False,
        active=True,
    )

    unavailable["reason_code"] = (
        "OVERNIGHT_REFERENCE_UNAVAILABLE"
    )

    result = process_overnight_risk(
        unavailable,
        session_factory=factory,
        send_func=sent.append,
    )

    assert result["action"] == "UNAVAILABLE"
    assert read_state(factory).state == "GREEN"
    assert sent == []

    result = process_overnight_risk(
        payload("RED"),
        session_factory=factory,
        send_func=sent.append,
    )

    assert result["action"] == "ALERTED"
    assert read_state(factory).state == "RED"
    assert len(sent) == 1

def test_first_red_observation_sends_sms():
    factory = make_factory()
    sent = []

    result = process_overnight_risk(
        payload("RED"),
        session_factory=factory,
        send_func=sent.append,
    )

    assert result["action"] == "ALERTED"
    assert result["alert_sent"] is True
    assert len(sent) == 1
    assert "UNKNOWN -> RED" in sent[0]

    stored = read_state(factory)

    assert stored.state == "RED"
    assert stored.last_alerted_state == "RED"


def test_subscriber_overnight_uses_user_broker_and_phone(
    monkeypatch,
):
    factory = make_factory()
    broker = object()
    sent = []
    user_id = (
        "3f574a3f-f5df-4fa1-b199-3b0eb4c82742"
    )

    monkeypatch.setattr(
        service,
        "list_active_sms_subscriptions",
        lambda **kwargs: [
            {
                "user_context": {
                    "user_id": user_id,
                    "username": "kdixon",
                    "role": "BETA",
                },
                "phone_e164": "+15553271020",
            }
        ],
    )
    monkeypatch.setattr(
        service,
        "resolve_preferred_broker",
        lambda session, *, user_context: broker,
    )

    def fake_risk(
        *,
        broker_client,
        user_context,
    ):
        assert broker_client is broker
        assert user_context["username"] == "kdixon"
        return payload("RED")

    monkeypatch.setattr(
        service,
        "get_live_overnight_risk",
        fake_risk,
    )
    monkeypatch.setattr(
        service,
        "send_bxk_sms",
        lambda message, *, recipient: sent.append(
            (message, recipient)
        ),
    )
    monkeypatch.setattr(
        service,
        "overnight_delivery_allowed",
        lambda user_id, **kwargs: True,
    )

    results = service._run_subscriber_overnight_checks(
        session_factory=factory,
    )

    assert results[0]["action"] == "ALERTED"
    assert sent[0][1] == "+15553271020"
    assert "OVERNIGHT" in sent[0][0]


def test_overnight_send_gate_suppresses_delivery():
    factory = make_factory()
    sent = []

    result = process_overnight_risk(
        payload("RED"),
        session_factory=factory,
        send_func=sent.append,
        send_allowed_func=lambda state: False,
    )

    assert result["action"] == "STATE_UPDATED"
    assert result["alert_sent"] is False
    assert sent == []

    stored = read_state(factory)

    assert stored.state == "RED"
    assert stored.last_alerted_state is None


def test_overnight_sms_reports_risk_levels_without_order_directives():
    expected = [
        ("GREEN", "Low Risk"),
        ("YELLOW", "Moderate Risk"),
        ("ORANGE", "Moderate Risk"),
        ("RED", "High Risk"),
        ("CRITICAL", "High Risk"),
    ]
    for state, label in expected:
        data = payload(state)
        data["recommendation"] = "EXIT_REVIEW"
        message = service.build_overnight_sms("ORANGE", state, data)
        assert f"Risk level: {label}" in message
        assert "Action:" not in message
        assert "EXIT_REVIEW" not in message
