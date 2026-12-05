import logging
from datetime import datetime, timezone

from flask import Flask, abort, jsonify, redirect, render_template, request
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash

from app.config import Config
from app.errors import ApiError
from app.routes.admin import admin_api
from app.routes.auth import auth_api
from app.routes.hospital import hospital_api
from app.routes.public import public_api
from app.routes.requests import requests_api
from app.services.accounts import normalize_email, password_hash
from app.services.authentication import current_account
from app.services.json_storage import JsonStore, StorageError
from app.services.postgres_storage import PostgresStore


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)
    if not app.config.get("TESTING") and not app.config.get("SECRET_KEY"):
        raise RuntimeError("SECRET_KEY must be configured; generate one with: python -c 'import secrets; print(secrets.token_hex(32))'")

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    if app.config.get("TESTING"):
        store = JsonStore(app.config["DATA_DIR"], app.config["SEED_DIR"])
    else:
        database_url = app.config.get("DATABASE_URL")
        if not database_url:
            raise RuntimeError("DATABASE_URL must be configured for production storage.")
        store = PostgresStore(database_url, app.config["SEED_DIR"])
    store.initialize()
    def ensure_super_admin(accounts):
        if any(row.get("role") == "super_admin" and row.get("active", True) for row in accounts):
            return accounts, None
        initial_password = app.config.get("ADMIN_INITIAL_PASSWORD")
        admin_email = app.config.get("ADMIN_EMAIL", "")
        if initial_password:
            initial_password_hash = password_hash(initial_password)
        else:
            legacy_username = app.config.get("LEGACY_ADMIN_USERNAME")
            initial_password_hash = app.config.get("LEGACY_ADMIN_PASSWORD_HASH")
            if not legacy_username or not initial_password_hash:
                raise RuntimeError("ADMIN_INITIAL_PASSWORD is required to initialize the first administrator.")
            try:
                admin_email = normalize_email(admin_email)
                check_password_hash(initial_password_hash, "healthalert-bootstrap-validation")
            except (ApiError, TypeError, ValueError) as error:
                raise RuntimeError("Legacy administrator credentials are invalid; configure ADMIN_EMAIL and ADMIN_INITIAL_PASSWORD.") from error
        initial_admin = {
            "account_id": "initial-super-administrator",
            "email": normalize_email(admin_email),
            "display_name": "HealthAlert Super Administrator",
            "role": "super_admin",
            "hospital_id": None,
            "password_hash": initial_password_hash,
            "must_change_password": not bool(initial_password),
            "active": True,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "created_by": "system",
            "reset_token_hash": None,
            "reset_token_expires_at": None,
        }
        accounts.append(initial_admin)
        return accounts, initial_admin

    store.mutate(
        "accounts.json",
        ensure_super_admin,
        actor="system",
        action="bootstrap_super_admin",
        resource_id="initial-super-administrator",
    )
    app.extensions["healthalert_store"] = store
    app.register_blueprint(public_api)
    app.register_blueprint(admin_api)
    app.register_blueprint(auth_api)
    app.register_blueprint(requests_api)
    app.register_blueprint(hospital_api)

    @app.after_request
    def set_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "img-src 'self' data:; object-src 'none'; base-uri 'self'; "
            "form-action 'self'; frame-ancestors 'none'",
        )
        return response

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/hospitals")
    def find_hospitals_page():
        return render_template("hospitals.html")

    @app.get("/hospitals/<hospital_id>")
    def hospital_detail_page(hospital_id):
        if not any(
            row["hospital_id"] == hospital_id
            for row in store.read("hospitals.json")
        ):
            abort(404)
        return render_template("hospital_detail.html", hospital_id=hospital_id)

    @app.get("/resources")
    def resources_page():
        return render_template("resources.html")

    @app.get("/requests")
    def service_requests_page():
        return render_template("requests.html")

    @app.get("/emergency")
    def emergency_page():
        return render_template("emergency.html")

    @app.get("/first-aid")
    def first_aid_page():
        return render_template("first_aid.html")

    @app.get("/admin")
    def admin_page():
        account = current_account()
        if account and account["role"] in {"hospital_admin", "hospital_staff"}:
            return redirect("/hospital")
        return render_template("admin.html")

    @app.get("/hospital")
    def hospital_page():
        account = current_account()
        if account is None:
            return redirect("/admin")
        return render_template("hospital.html")

    @app.get("/track")
    def track_page():
        return render_template("track.html")

    @app.get("/reset-password")
    def reset_password_page():
        return render_template("reset_password.html")

    @app.errorhandler(ApiError)
    def handle_api_error(error):
        return jsonify(error={"code": error.code, "message": error.message}), error.status

    @app.errorhandler(StorageError)
    def handle_storage_error(error):
        app.logger.exception("Storage operation failed")
        return jsonify(error={"code": "storage_error", "message": "The data store could not complete the request."}), 500

    @app.errorhandler(HTTPException)
    def handle_http_error(error):
        if request.path.startswith("/api/"):
            return jsonify(error={"code": error.name.lower().replace(" ", "_"), "message": error.description}), error.code
        return error

    @app.errorhandler(Exception)
    def handle_unexpected_error(error):
        app.logger.exception("Unhandled request error")
        if request.path.startswith("/api/"):
            return jsonify(error={"code": "internal_error", "message": "The request could not be completed."}), 500
        return "The request could not be completed.", 500

    return app
