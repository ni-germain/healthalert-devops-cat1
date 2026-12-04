import json
import logging
import smtplib
import ssl
from email.message import EmailMessage
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen


logger = logging.getLogger(__name__)

REQUEST_TYPE_LABELS = {
    "appointments": "Appointment",
    "beds": "Hospital bed",
    "ambulances": "Ambulance",
}


def _mail_settings(config):
    return {
        "server": config.get("MAIL_SERVER") or config.get("SMTP_HOST"),
        "port": config.get("MAIL_PORT") or config.get("SMTP_PORT", 587),
        "use_tls": (
            config.get("MAIL_USE_TLS")
            if config.get("MAIL_USE_TLS") is not None
            else config.get("SMTP_USE_TLS", True)
        ),
        "username": config.get("MAIL_USERNAME") or config.get("SMTP_USERNAME"),
        "password": config.get("MAIL_PASSWORD") or config.get("SMTP_PASSWORD"),
        "sender": config.get("MAIL_DEFAULT_SENDER") or config.get("SMTP_FROM"),
    }


def email_configuration_status(config):
    settings = _mail_settings(config)
    if not settings["server"] or not settings["sender"]:
        return "not_configured"
    if settings["server"].casefold() == "smtp.gmail.com" and not all(
        (settings["username"], settings["password"])
    ):
        return "not_configured"
    return "configured"


def check_smtp_connection(config):
    if email_configuration_status(config) != "configured":
        return "not_configured"
    settings = _mail_settings(config)
    with smtplib.SMTP(
        settings["server"],
        settings["port"],
        timeout=config["NOTIFICATION_TIMEOUT_SECONDS"],
    ) as client:
        if settings["use_tls"]:
            client.starttls(context=ssl.create_default_context())
        if settings["username"]:
            client.login(settings["username"], settings["password"] or "")
    return "configured"


def _message_body(notification):
    lines = [
        "HealthAlert",
        "Hospital Resource Availability and Emergency Response Information System",
    ]
    if notification.get("patient_name"):
        lines.append(f"Patient: {notification['patient_name']}")
    lines.extend(
        [
            f"Request reference: {notification['reference_number']}",
            f"Hospital: {notification['hospital_name']}",
            f"Request type: {REQUEST_TYPE_LABELS.get(notification.get('request_type'), notification.get('request_type', 'Service'))}",
            f"Service: {notification['service']}",
            f"Current status: {notification.get('request_status', 'Pending')}",
            f"Update: {notification['message']}",
            f"Next steps: {notification['next_steps']}",
        ]
    )
    if notification.get("request_type") == "ambulances":
        lines.append(
            "This message is not an ambulance dispatch, departure, or arrival confirmation."
        )
    return "\n".join(lines)


def _send_email(recipient, subject, body, config):
    settings = _mail_settings(config)
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = settings["sender"]
    message["To"] = recipient
    message.set_content(body)
    with smtplib.SMTP(
        settings["server"],
        settings["port"],
        timeout=config["NOTIFICATION_TIMEOUT_SECONDS"],
    ) as client:
        if settings["use_tls"]:
            client.starttls(context=ssl.create_default_context())
        if settings["username"]:
            client.login(settings["username"], settings["password"] or "")
        refused = client.send_message(message)
        if recipient in refused:
            raise smtplib.SMTPRecipientsRefused(refused)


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


def send_optional_channels(
    notification, request_record, config, *, channels_to_send=None
):
    status = {}
    selected_channels = set(channels_to_send or ("email", "sms"))
    body = _message_body(notification)
    if "email" in selected_channels:
        if not request_record.get("email"):
            status["email"] = "not_provided"
        elif email_configuration_status(config) == "not_configured":
            status["email"] = "not_configured"
        else:
            notification_id = notification.get("notification_id", "unknown")
            logger.info("Attempting email delivery for notification %s.", notification_id)
            try:
                _send_email(
                    request_record["email"],
                    f"HealthAlert update: {notification['reference_number']}",
                    body,
                    config,
                )
                logger.info("SMTP accepted email for notification %s.", notification_id)
                status["email"] = "sent"
            except (OSError, smtplib.SMTPException, ValueError) as error:
                logger.warning(
                    "Email delivery failed for notification %s (%s).",
                    notification_id,
                    type(error).__name__,
                )
                status["email"] = "failed"

    if "sms" in selected_channels:
        if not request_record.get("phone"):
            status["sms"] = "not_provided"
        elif not config["SMS_PROVIDER_URL"] or not config["SMS_PROVIDER_TOKEN"]:
            status["sms"] = "not_configured"
        else:
            try:
                _send_sms(request_record["phone"], body, config)
                status["sms"] = "sent"
            except (HTTPError, URLError, OSError, TimeoutError, ValueError) as error:
                logger.warning("SMS notification delivery failed (%s).", type(error).__name__)
                status["sms"] = "failed"
    return status
