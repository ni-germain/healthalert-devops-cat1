from app.services.notification_delivery import (
    check_smtp_connection,
    email_configuration_status,
    send_optional_channels,
)


def test_gmail_smtp_uses_starttls_and_reports_success(monkeypatch):
    calls = {}

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            calls["connection"] = (host, port, timeout)

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def starttls(self, *, context):
            calls["tls"] = context

        def login(self, username, password):
            calls["login"] = (username, password)

        def send_message(self, message):
            calls["message"] = message
            return {}

    monkeypatch.setattr("app.services.notification_delivery.smtplib.SMTP", FakeSMTP)
    config = {
        "SMTP_HOST": "smtp.gmail.com",
        "SMTP_PORT": 587,
        "SMTP_USERNAME": "healthalert@gmail.com",
        "SMTP_PASSWORD": "test-app-password",
        "SMTP_FROM": "healthalert@gmail.com",
        "SMTP_USE_TLS": True,
        "NOTIFICATION_TIMEOUT_SECONDS": 8,
        "SMS_PROVIDER_URL": "",
        "SMS_PROVIDER_TOKEN": "",
    }

    status = send_optional_channels(
        {
            "reference_number": "HA-TEST-123",
            "hospital_name": "Test Hospital",
            "patient_name": "Test Patient",
            "request_type": "appointments",
            "request_status": "Pending",
            "service": "Appointment",
            "message": "Your request was approved.",
            "next_steps": "Contact the hospital.",
        },
        {"email": "patient@example.com"},
        config,
    )

    assert status["email"] == "sent"
    assert calls["connection"] == ("smtp.gmail.com", 587, 8)
    assert calls["login"] == ("healthalert@gmail.com", "test-app-password")
    assert calls["message"]["To"] == "patient@example.com"
    assert calls["message"]["From"] == "healthalert@gmail.com"
    assert "HA-TEST-123" in calls["message"].get_content()
    assert "Test Patient" in calls["message"].get_content()
    assert "Current status: Pending" in calls["message"].get_content()


def test_gmail_smtp_failure_is_not_reported_as_sent(monkeypatch):
    class FailedSMTP:
        def __init__(self, *_args, **_kwargs):
            raise OSError("SMTP connection failed")

    monkeypatch.setattr("app.services.notification_delivery.smtplib.SMTP", FailedSMTP)
    config = {
        "SMTP_HOST": "smtp.gmail.com",
        "SMTP_PORT": 587,
        "SMTP_USERNAME": "healthalert@gmail.com",
        "SMTP_PASSWORD": "test-app-password",
        "SMTP_FROM": "healthalert@gmail.com",
        "SMTP_USE_TLS": True,
        "NOTIFICATION_TIMEOUT_SECONDS": 8,
        "SMS_PROVIDER_URL": "",
        "SMS_PROVIDER_TOKEN": "",
    }

    status = send_optional_channels(
        {
            "reference_number": "HA-TEST-123",
            "hospital_name": "Test Hospital",
            "service": "Appointment",
            "message": "Your request was approved.",
            "next_steps": "Contact the hospital.",
        },
        {"email": "patient@example.com"},
        config,
    )

    assert status["email"] == "failed"


def test_gmail_connection_status_and_test_do_not_send_a_message(monkeypatch):
    calls = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            calls.append(("connect", host, port, timeout))

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def starttls(self, *, context):
            calls.append(("tls", context is not None))

        def login(self, username, password):
            calls.append(("login", username, password))

        def send_message(self, _message):
            calls.append(("send",))
            return {}

    monkeypatch.setattr("app.services.notification_delivery.smtplib.SMTP", FakeSMTP)
    config = {
        "MAIL_SERVER": "smtp.gmail.com",
        "MAIL_PORT": 587,
        "MAIL_USERNAME": "healthalert@gmail.com",
        "MAIL_PASSWORD": "test-app-password",
        "MAIL_DEFAULT_SENDER": "healthalert@gmail.com",
        "MAIL_USE_TLS": True,
        "NOTIFICATION_TIMEOUT_SECONDS": 8,
    }

    assert email_configuration_status(config) == "configured"
    assert check_smtp_connection(config) == "configured"
    assert ("send",) not in calls
