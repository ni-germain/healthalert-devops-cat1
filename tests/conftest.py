import pytest

from app import create_app


@pytest.fixture
def app(tmp_path):
    return create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-key-not-for-production",
            "ADMIN_EMAIL": "admin@healthalert.rw",
            "ADMIN_INITIAL_PASSWORD": "test-only-password",
            "DATA_DIR": str(tmp_path / "data"),
            "SESSION_COOKIE_SECURE": False,
        }
    )


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def admin_headers(client):
    response = client.post(
        "/api/auth/login",
        json={"email": "admin@healthalert.rw", "password": "test-only-password"},
    )
    assert response.status_code == 200
    return {"X-CSRF-Token": response.json["csrf_token"]}
