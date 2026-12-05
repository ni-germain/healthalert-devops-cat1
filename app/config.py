import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env", override=False)


MAIL_SERVER = os.getenv("MAIL_SERVER") or os.getenv("SMTP_HOST")
MAIL_PORT = int(os.getenv("MAIL_PORT") or os.getenv("SMTP_PORT", "587"))
MAIL_USE_TLS = (
    os.getenv("MAIL_USE_TLS") or os.getenv("SMTP_USE_TLS", "true")
).lower() == "true"
MAIL_USERNAME = os.getenv("MAIL_USERNAME") or os.getenv("SMTP_USERNAME")
MAIL_PASSWORD = os.getenv("MAIL_PASSWORD") or os.getenv("SMTP_PASSWORD")
MAIL_DEFAULT_SENDER = os.getenv("MAIL_DEFAULT_SENDER") or os.getenv("SMTP_FROM")


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY")
    ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "admin@healthalert.rw")
    ADMIN_INITIAL_PASSWORD = os.getenv("ADMIN_INITIAL_PASSWORD")
    LEGACY_ADMIN_USERNAME = os.getenv("ADMIN_USERNAME")
    LEGACY_ADMIN_PASSWORD_HASH = os.getenv("ADMIN_PASSWORD_HASH")
    DATA_DIR = os.getenv("DATA_DIR", str(PROJECT_ROOT / "instance" / "data"))
    DATABASE_URL = os.getenv("DATABASE_URL")
    SEED_DIR = str(Path(__file__).resolve().parent / "seed_data")
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "false").lower() == "true"
    PERMANENT_SESSION_LIFETIME = 60 * 60 * 2
    SESSION_REFRESH_EACH_REQUEST = True
    MAX_CONTENT_LENGTH = 64 * 1024
    MAIL_SERVER = MAIL_SERVER
    MAIL_PORT = MAIL_PORT
    MAIL_USE_TLS = MAIL_USE_TLS
    MAIL_USERNAME = MAIL_USERNAME
    MAIL_PASSWORD = MAIL_PASSWORD
    MAIL_DEFAULT_SENDER = MAIL_DEFAULT_SENDER
    SMTP_HOST = MAIL_SERVER
    SMTP_PORT = MAIL_PORT
    SMTP_USE_TLS = MAIL_USE_TLS
    SMTP_USERNAME = MAIL_USERNAME
    SMTP_PASSWORD = MAIL_PASSWORD
    SMTP_FROM = MAIL_DEFAULT_SENDER
    SMS_PROVIDER_URL = os.getenv("SMS_PROVIDER_URL")
    SMS_PROVIDER_TOKEN = os.getenv("SMS_PROVIDER_TOKEN")
    NOTIFICATION_TIMEOUT_SECONDS = 8
