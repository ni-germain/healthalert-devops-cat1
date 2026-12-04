import secrets
from datetime import datetime, timezone

from flask import Blueprint, current_app, jsonify, session

from app.errors import ApiError
from app.services.accounts import (
    authenticate,
    consume_password_reset,
    issue_password_reset,
    new_account,
    normalize_email,
    password_hash,
    public_account,
    validate_password,
)
from app.services.authentication import (
    authenticated_required,
    create_csrf_token,
    csrf_protected,
    current_account,
    require_json_object,
    role_required,
    verify_current_password,
)


auth_api = Blueprint("auth_api", __name__, url_prefix="/api")


def _store():
    return current_app.extensions["healthalert_store"]


def _account_by_id(accounts, account_id):
    return next((row for row in accounts if row["account_id"] == account_id), None)


@auth_api.get("/admin/session")
def admin_session():
    account = current_account()
    if account is None:
        return jsonify(authenticated=False)
    return jsonify(
        authenticated=True,
        account=public_account(account),
        username=account["email"],
        csrf_token=session.get("csrf_token"),
    )


@auth_api.get("/security/csrf")
def csrf_token():
    return jsonify(csrf_token=create_csrf_token())


@auth_api.post("/admin/login")
@auth_api.post("/auth/login")
def login():
    payload = require_json_object()
    email = payload.get("email")
    password = payload.get("password")
    if not isinstance(email, str) or not isinstance(password, str):
        raise ApiError(400, "credentials_required", "Email and password are required.")
    try:
        account = authenticate(_store().read("accounts.json"), email, password)
    except ApiError:
        account = None
    if account is None:
        raise ApiError(401, "invalid_credentials", "The email or password was not accepted.")
    session.clear()
    session.permanent = True
    session["account_id"] = account["account_id"]
    session["csrf_token"] = secrets.token_urlsafe(32)
    return jsonify(
        authenticated=True,
        account=public_account(account),
        csrf_token=session["csrf_token"],
    )


@auth_api.post("/admin/logout")
@auth_api.post("/auth/logout")
@authenticated_required
@csrf_protected
def logout():
    if current_account() is None:
        raise ApiError(401, "authentication_required", "Sign in is required for this operation.")
    session.clear()
    return jsonify(authenticated=False)


@auth_api.put("/auth/password")
@authenticated_required
@csrf_protected
def change_password():
    payload = require_json_object()
    account = current_account()
    current_password = payload.get("current_password")
    new_password = validate_password(payload.get("new_password"))
    if not isinstance(current_password, str) or not verify_current_password(account, current_password):
        raise ApiError(400, "invalid_current_password", "The current password was not accepted.")

    def update(accounts):
        record = _account_by_id(accounts, account["account_id"])
        if record is None:
            raise ApiError(401, "authentication_required", "Sign in is required for this operation.")
        record["password_hash"] = password_hash(new_password)
        record["must_change_password"] = False
        record["password_changed_at"] = datetime.now(timezone.utc).isoformat()
        return accounts, record

    _store().mutate(
        "accounts.json",
        update,
        actor=account["email"],
        action="change_password",
        resource_id=account["account_id"],
    )
    return jsonify(changed=True)


@auth_api.post("/auth/password/reset")
def complete_password_reset():
    payload = require_json_object()
    email = normalize_email(payload.get("email"))
    new_password = payload.get("new_password")

    def update(accounts):
        record = next((row for row in accounts if row.get("email") == email), None)
        if record is None:
            raise ApiError(400, "invalid_reset_token", "The password reset link is invalid or expired.")
        consume_password_reset(record, payload.get("reset_token"), new_password)
        record["password_changed_at"] = datetime.now(timezone.utc).isoformat()
        return accounts, record

    _store().mutate(
        "accounts.json",
        update,
        actor="password-reset",
        action="complete_password_reset",
        resource_id=email,
    )
    return jsonify(changed=True)


@auth_api.post("/admin/accounts")
@role_required("super_admin", "hospital_admin")
@csrf_protected
def create_hospital_account():
    actor = current_account()
    payload = require_json_object()
    hospitals = _store().read("hospitals.json")
    hospital_ids = {row["hospital_id"] for row in hospitals}
    assigned_hospital = actor["hospital_id"] if actor["role"] == "hospital_admin" else None
    permitted_roles = (
        {"hospital_staff"}
        if actor["role"] == "hospital_admin"
        else {"hospital_admin", "hospital_staff"}
    )
    account, generated_password = new_account(
        payload,
        actor=actor["email"],
        hospital_ids=hospital_ids,
        assigned_hospital_id=assigned_hospital,
        permitted_roles=permitted_roles,
    )

    def add(accounts):
        if any(row["email"] == account["email"] for row in accounts):
            raise ApiError(409, "account_exists", "An account already uses that email.")
        accounts.append(account)
        return accounts, account

    _store().mutate(
        "accounts.json",
        add,
        actor=actor["email"],
        action="create_account",
        resource_id=account["account_id"],
    )
    response = {"account": public_account(account)}
    if generated_password:
        response["temporary_password"] = generated_password
    return jsonify(response), 201


@auth_api.get("/admin/accounts")
@role_required("super_admin", "hospital_admin")
def list_hospital_accounts():
    actor = current_account()
    accounts = _store().read("accounts.json")
    if actor["role"] == "hospital_admin":
        accounts = [
            row for row in accounts
            if row.get("hospital_id") == actor["hospital_id"]
        ]
    else:
        accounts = [row for row in accounts if row.get("role") != "super_admin"]
    return jsonify(items=[public_account(row) for row in accounts])


@auth_api.post("/admin/accounts/<account_id>/reset-password")
@role_required("super_admin", "hospital_admin")
@csrf_protected
def issue_account_reset(account_id):
    actor = current_account()
    reset_link_token = None

    def update(accounts):
        nonlocal reset_link_token
        account = _account_by_id(accounts, account_id)
        if account is None:
            raise ApiError(404, "account_not_found", "No account matches that ID.")
        if actor["role"] == "hospital_admin" and account.get("hospital_id") != actor["hospital_id"]:
            raise ApiError(404, "account_not_found", "No account matches that ID.")
        reset_link_token = issue_password_reset(account)
        return accounts, account

    _store().mutate(
        "accounts.json",
        update,
        actor=actor["email"],
        action="issue_password_reset",
        resource_id=account_id,
    )
    return jsonify(reset_token=reset_link_token, expires_in_seconds=1800)
