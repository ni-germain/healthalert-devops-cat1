import re
import secrets
from datetime import datetime, timedelta, timezone

from werkzeug.security import check_password_hash, generate_password_hash

from app.errors import ApiError


EMAIL_PATTERN = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,63}$")
ROLES = {"hospital_admin", "hospital_staff"}


def normalize_email(value):
    if not isinstance(value, str):
        raise ApiError(400, "invalid_email", "A valid email address is required.")
    email = value.strip().casefold()
    local, separator, domain = email.partition("@")
    if separator and domain.endswith(".") and not domain.endswith(".."):
        email = f"{local}@{domain[:-1]}"
    if len(email) > 320 or not EMAIL_PATTERN.fullmatch(email):
        raise ApiError(400, "invalid_email", "A valid email address is required.")
    return email


def validate_password(value):
    if not isinstance(value, str) or len(value) < 12 or len(value) > 256:
        raise ApiError(400, "weak_password", "Passwords must contain 12 to 256 characters.")
    return value


def password_hash(value):
    return generate_password_hash(validate_password(value), method="scrypt")


def public_account(account):
    return {
        key: account.get(key)
        for key in ("account_id", "email", "display_name", "role", "hospital_id", "must_change_password")
    }


def authenticate(accounts, email, password):
    email = normalize_email(email)
    if not isinstance(password, str):
        return None
    account = next(
        (row for row in accounts if row.get("email") == email and row.get("active", True)),
        None,
    )
    if account is None:
        return None
    try:
        return account if check_password_hash(account["password_hash"], password) else None
    except (KeyError, ValueError, TypeError):
        return None


def new_account(payload, *, actor, hospital_ids, assigned_hospital_id=None, permitted_roles=None):
    email = normalize_email(payload.get("email"))
    role = payload.get("role")
    permitted = permitted_roles or ROLES
    if role not in permitted:
        raise ApiError(400, "invalid_role", "The requested account role is not permitted.")
    hospital_id = assigned_hospital_id or payload.get("hospital_id")
    if hospital_id not in hospital_ids:
        raise ApiError(400, "invalid_hospital", "Choose a registered hospital for this account.")
    display_name = payload.get("display_name", email)
    if not isinstance(display_name, str) or not display_name.strip() or len(display_name.strip()) > 100:
        raise ApiError(400, "invalid_display_name", "display_name must be 1 to 100 characters.")
    password = payload.get("password")
    if password is None:
        password = secrets.token_urlsafe(24)
    account = {
        "account_id": secrets.token_hex(16),
        "email": email,
        "display_name": display_name.strip(),
        "role": role,
        "hospital_id": hospital_id,
        "password_hash": password_hash(password),
        "must_change_password": "password" not in payload,
        "active": True,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "created_by": actor,
        "reset_token_hash": None,
        "reset_token_expires_at": None,
    }
    return account, password if "password" not in payload else None


def issue_password_reset(account):
    token = secrets.token_urlsafe(32)
    account["reset_token_hash"] = generate_password_hash(token, method="scrypt")
    account["reset_token_expires_at"] = (
        datetime.now(timezone.utc) + timedelta(minutes=30)
    ).isoformat()
    return token


def consume_password_reset(account, token, new_password):
    if not isinstance(token, str) or not account.get("reset_token_hash"):
        raise ApiError(400, "invalid_reset_token", "The password reset link is invalid or expired.")
    try:
        expires = datetime.fromisoformat(account["reset_token_expires_at"])
        valid = expires > datetime.now(timezone.utc) and check_password_hash(
            account["reset_token_hash"], token
        )
    except (KeyError, TypeError, ValueError):
        valid = False
    if not valid:
        raise ApiError(400, "invalid_reset_token", "The password reset link is invalid or expired.")
    account["password_hash"] = password_hash(new_password)
    account["must_change_password"] = False
    account["reset_token_hash"] = None
    account["reset_token_expires_at"] = None
