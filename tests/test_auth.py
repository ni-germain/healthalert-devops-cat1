from app import create_app
from app.services.accounts import normalize_email, password_hash


def test_email_normalization_accepts_a_terminal_dns_dot(client):
    assert normalize_email(" ADMIN@healthalert.rw. ") == "admin@healthalert.rw"
    response = client.post(
        "/api/auth/login",
        json={"email": "admin@healthalert.rw.", "password": "test-only-password"},
    )
    assert response.status_code == 200


def test_csrf_token_survives_repeated_page_loads(client):
    first_token = client.get("/api/security/csrf").json["csrf_token"]
    second_token = client.get("/api/security/csrf").json["csrf_token"]

    assert second_token == first_token
    response = client.post(
        "/api/requests/beds",
        headers={"X-CSRF-Token": first_token},
        json={},
    )
    assert response.status_code == 400
    assert response.json["error"]["code"] == "hospital_required"


def test_legacy_password_hash_bootstraps_super_admin_without_plaintext(tmp_path):
    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-key-not-for-production",
            "ADMIN_INITIAL_PASSWORD": None,
            "LEGACY_ADMIN_USERNAME": "admin",
            "LEGACY_ADMIN_PASSWORD_HASH": password_hash("legacy-test-password"),
            "DATA_DIR": str(tmp_path / "data"),
            "SESSION_COOKIE_SECURE": False,
        }
    )
    client = app.test_client()

    response = client.post(
        "/api/auth/login",
        json={
            "email": "admin@healthalert.rw",
            "password": "legacy-test-password",
        },
    )

    assert response.status_code == 200
    assert response.json["account"]["role"] == "super_admin"
    assert response.json["account"]["must_change_password"] is True
    assert "password_hash" not in response.json["account"]
    changed = client.put(
        "/api/auth/password",
        headers={"X-CSRF-Token": response.json["csrf_token"]},
        json={
            "current_password": "legacy-test-password",
            "new_password": "new-strong-test-password",
        },
    )
    assert changed.status_code == 200
    assert client.get("/api/admin/session").json["account"]["must_change_password"] is False

    next_client = app.test_client()
    assert next_client.post(
        "/api/auth/login",
        json={"email": "admin@healthalert.rw", "password": "legacy-test-password"},
    ).status_code == 401
    assert next_client.post(
        "/api/auth/login",
        json={"email": "admin@healthalert.rw", "password": "new-strong-test-password"},
    ).status_code == 200
