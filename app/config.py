import os
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY")
    ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "admin@healthalert.rw")
    ADMIN_INITIAL_PASSWORD = os.getenv("ADMIN_INITIAL_PASSWORD")
    LEGACY_ADMIN_USERNAME = os.getenv("ADMIN_USERNAME")
    LEGACY_ADMIN_PASSWORD_HASH = os.getenv("ADMIN_PASSWORD_HASH")
    DATA_DIR = os.getenv("DATA_DIR", str(PROJECT_ROOT / "instance" / "data"))
    SEED_DIR = str(Path(__file__).resolve().parent / "seed_data")
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "false").lower() == "true"
    PERMANENT_SESSION_LIFETIME = 60 * 60 * 2
    SESSION_REFRESH_EACH_REQUEST = True
    MAX_CONTENT_LENGTH = 64 * 1024
    SMTP_HOST = os.getenv("SMTP_HOST")
    SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
    SMTP_USERNAME = os.getenv("SMTP_USERNAME")
    SMTP_PASSWORD = os.getenv("SMTP_PASSWORD")
    SMTP_FROM = os.getenv("SMTP_FROM")
    SMTP_USE_TLS = os.getenv("SMTP_USE_TLS", "true").lower() == "true"
    SMS_PROVIDER_URL = os.getenv("SMS_PROVIDER_URL")
    SMS_PROVIDER_TOKEN = os.getenv("SMS_PROVIDER_TOKEN")
    NOTIFICATION_TIMEOUT_SECONDS = 8
