import hmac
import secrets
from functools import wraps

from flask import current_app, jsonify, request, session
from werkzeug.security import check_password_hash

from app.errors import ApiError


def current_account():
    account_id = session.get("account_id")
    if not account_id:
        return None
    store = current_app.extensions["healthalert_store"]
    return next(
        (
            account
            for account in store.read("accounts.json")
            if account.get("account_id") == account_id and account.get("active", True)
        ),
        None,
    )


def verify_current_password(account, password):
    try:
        return check_password_hash(account["password_hash"], password)
    except (KeyError, TypeError, ValueError):
        return False


def create_csrf_token():
    session.permanent = True
    token = session.get("csrf_token")
    if not isinstance(token, str) or not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


def authenticated_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        account = current_account()
        if account is None:
            return jsonify(
                error={
                    "code": "authentication_required",
                    "message": "Sign in is required for this operation.",
                }
            ), 401
        if account.get("must_change_password") and request.endpoint not in {
            "auth_api.change_password",
            "auth_api.logout",
        }:
            raise ApiError(
                403,
                "password_change_required",
                "Change your temporary password before continuing.",
            )
        return view(*args, **kwargs)

    return wrapped


def role_required(*roles):
    def decorate(view):
        @wraps(view)
        @authenticated_required
        def wrapped(*args, **kwargs):
            account = current_account()
            if account["role"] not in roles:
                raise ApiError(403, "role_forbidden", "Your account role cannot perform this operation.")
            return view(*args, **kwargs)

        return wrapped

    return decorate


def admin_required(view):
    return role_required("super_admin")(view)


def csrf_protected(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        expected = session.get("csrf_token", "")
        supplied = request.headers.get("X-CSRF-Token", "")
        if not expected or not hmac.compare_digest(expected, supplied):
            return jsonify(
                error={
                    "code": "csrf_failed",
                    "message": "The request could not be verified. Reload and try again.",
                }
            ), 403
        return view(*args, **kwargs)

    return wrapped


def require_json_object():
    if not request.is_json:
        raise ApiError(415, "json_required", "Send the request body as application/json.")
    try:
        value = request.get_json()
    except (ValueError, TypeError) as error:
        raise ApiError(400, "invalid_json", "The request body must contain valid JSON.") from error
    if not isinstance(value, dict):
        raise ApiError(400, "invalid_json_shape", "The JSON request body must be an object.")
    return value
