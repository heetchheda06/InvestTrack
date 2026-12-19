from datetime import date, timedelta
from types import SimpleNamespace

from app.alerts import compute_alerts
from app.routers.alerts import send_due_reminder_email_if_needed


def _fd(id_=1, name="HDFC FD", maturity_date=date(2026, 6, 20)):
    return SimpleNamespace(
        id=id_,
        name=name,
        asset_type="fd",
        fd_number="FD987654",
        principal_amount=50000.0,
        interest_rate=7.0,
        start_date=date(2025, 6, 20),
        maturity_date=maturity_date,
        current_value=53500.0,
        status="active",
        transactions=[],
    )


def test_10_day_window_and_2_day_repeat_cycle():
    fd = _fd(maturity_date=date(2026, 6, 20))
    # Day 9 (11 days before): nothing shown
    assert compute_alerts([fd], [], as_of_date=date(2026, 6, 9)) == []

    # Day 10 (10 days before): first appears
    a10 = compute_alerts([fd], [], as_of_date=date(2026, 6, 10))
    assert len(a10) == 1
    assert "10 days" in a10[0]["message"]

    # Dismissed ("Remind me later") on 10th -> snoozed until 12th
    states = [
        SimpleNamespace(
            investment_id=1,
            alert_type="expiring_soon",
            dismissed_at=None,
            snoozed_until=date(2026, 6, 12),
            target_date=date(2026, 6, 20),
        )
    ]
    assert compute_alerts([fd], states, as_of_date=date(2026, 6, 11)) == []
    a12 = compute_alerts([fd], states, as_of_date=date(2026, 6, 12))
    assert len(a12) == 1
    assert "8 days" in a12[0]["message"]

    # Never dismissed -> visible every day through 20th
    for d in range(10, 21):
        res = compute_alerts([fd], [], as_of_date=date(2026, 6, d))
        assert len(res) == 1
    assert "today" in compute_alerts([fd], [], as_of_date=date(2026, 6, 20))[0]["message"].lower()


def test_overdue_stops_after_10_days_and_date_edit_resets():
    fd = _fd(maturity_date=date(2026, 6, 20))
    # Overdue by 5 days -> still shown
    a_over5 = compute_alerts([fd], [], as_of_date=date(2026, 6, 25))
    assert len(a_over5) == 1
    assert "overdue by 5 days" in a_over5[0]["message"]

    # Overdue by 10 days -> last day shown
    assert len(compute_alerts([fd], [], as_of_date=date(2026, 6, 30))) == 1

    # Overdue by 11 days -> stopped in normal reminders, visible only in archive
    assert compute_alerts([fd], [], as_of_date=date(2026, 7, 1)) == []
    archived = compute_alerts([fd], [], as_of_date=date(2026, 7, 1), include_overdue_archive=True)
    assert len(archived) == 1
    assert archived[0]["is_archived_overdue"] is True

    # Editing the date resets suppression even if old date was permanently dismissed
    old_dismiss = [
        SimpleNamespace(
            investment_id=1,
            alert_type="expiring_soon",
            dismissed_at="2026-06-10T10:00:00",
            snoozed_until=None,
            target_date=date(2026, 6, 20),
        )
    ]
    fd_edited = _fd(maturity_date=date(2026, 6, 28))
    res_new = compute_alerts([fd_edited], old_dismiss, as_of_date=date(2026, 6, 20))
    assert len(res_new) == 1


def test_custom_settings_leap_year_and_combined_email(monkeypatch):
    settings = SimpleNamespace(
        reminder_start_days=7,
        reminder_repeat_days=3,
        reminder_lic_enabled=True,
        reminder_fd_enabled=True,
        reminder_other_enabled=True,
        reminder_sip_enabled=True,
        reminder_email_enabled=True,
        reminder_last_email_date=None,
    )
    # Leap year Feb 29 -> 7 days before is Feb 22
    leap_fd = _fd(id_=2, name="Leap FD", maturity_date=date(2024, 2, 29))
    assert compute_alerts([leap_fd], [], as_of_date=date(2024, 2, 21), settings=settings) == []
    alerts = compute_alerts([leap_fd], [], as_of_date=date(2024, 2, 22), settings=settings)
    assert len(alerts) == 1
    assert "7 days" in alerts[0]["message"]

    # Combined email sent once per day, no amounts
    sent_calls = []

    def fake_send(to_email, subject, body):
        sent_calls.append((to_email, subject, body))
        return True

    class FakeStore:
        def update_user_fields(self, uid, upd):
            user.reminder_last_email_date = upd.get("reminder_last_email_date")

    import app.routers.alerts as alerts_router
    monkeypatch.setattr(alerts_router, "send_security_alert_email", fake_send)

    user = SimpleNamespace(
        id=1,
        name="Alex",
        email="alex@example.com",
        reminder_email_enabled=True,
        reminder_last_email_date=None,
    )
    assert send_due_reminder_email_if_needed(user, alerts, FakeStore(), as_of_date=date(2024, 2, 22)) is True
    assert len(sent_calls) == 1
    assert "53,500" not in sent_calls[0][2]
    assert "50,000" not in sent_calls[0][2]
    # Calling again same day does not resend
    assert send_due_reminder_email_if_needed(user, alerts, FakeStore(), as_of_date=date(2024, 2, 22)) is False
