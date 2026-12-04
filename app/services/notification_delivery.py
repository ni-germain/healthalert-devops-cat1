import json
import logging
import smtplib
import ssl
from email.message import EmailMessage
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen


logger = logging.getLogger(__name__)


def _message_body(notification):
    return (
        f"HealthAlert request {notification['reference_number']}\n"
        f"Hospital: {notification['hospital_name']}\n"
        f"Service: {notification['service']}\n"
        f"Status: {notification['message']}\n"
        f"Next steps: {notification['next_steps']}\n"
        "For ambulance requests, this message is not a dispatch or arrival confirmation."
    )


def _send_email(recipient, subject, body, config):
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = config["SMTP_FROM"]
    message["To"] = recipient
    message.set_content(body)
    with smtplib.SMTP(
        config["SMTP_HOST"],
        config["SMTP_PORT"],
        timeout=config["NOTIFICATION_TIMEOUT_SECONDS"],
    ) as client:
        if config["SMTP_USE_TLS"]:
            client.starttls(context=ssl.create_default_context())
        if config["SMTP_USERNAME"]:
            client.login(config["SMTP_USERNAME"], config["SMTP_PASSWORD"] or "")
        client.send_message(message)


def _send_sms(recipient, body, config):
    endpoint = config["SMS_PROVIDER_URL"]
    if urlparse(endpoint).scheme != "https":
        raise ValueError("SMS provider URL must use HTTPS.")
    request = Request(
        endpoint,
        data=json.dumps({"to": recipient, "message": body}).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {config['SMS_PROVIDER_TOKEN']}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    with urlopen(request, timeout=config["NOTIFICATION_TIMEOUT_SECONDS"]) as response:
        if not 200 <= response.status < 300:
            raise OSError("SMS provider returned an unsuccessful status.")


def send_optional_channels(notification, request_record, config):
    status = {}
    body = _message_body(notification)
    if not request_record.get("email"):
        status["email"] = "not_provided"
    elif not config["SMTP_HOST"] or not config["SMTP_FROM"]:
        status["email"] = "not_configured"
    else:
        try:
            _send_email(
                request_record["email"],
                f"HealthAlert update: {notification['reference_number']}",
                body,
                config,
            )
            status["email"] = "sent"
        except (OSError, smtplib.SMTPException, ValueError):
            logger.warning("Email notification delivery failed.")
            status["email"] = "failed"

    if not request_record.get("phone"):
        status["sms"] = "not_provided"
    elif not config["SMS_PROVIDER_URL"] or not config["SMS_PROVIDER_TOKEN"]:
        status["sms"] = "not_configured"
    else:
        try:
            _send_sms(request_record["phone"], body, config)
            status["sms"] = "sent"
        except (HTTPError, URLError, OSError, TimeoutError, ValueError):
            logger.warning("SMS notification delivery failed.")
            status["sms"] = "failed"
    return status
