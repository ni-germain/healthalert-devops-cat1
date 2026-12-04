def test_admin_routes_require_authentication_and_csrf(client):
    assert client.get("/api/admin/audit").status_code == 401
    response = client.post(
        "/api/auth/login",
        json={"email": "admin@healthalert.rw", "password": "wrong-password"},
    )
    assert response.status_code == 401
    login = client.post(
        "/api/auth/login",
        json={"email": "admin@healthalert.rw", "password": "test-only-password"},
    )
    assert login.status_code == 200
    assert client.put(
        "/api/admin/hospitals/rw-chuk",
        json={"name": "Kigali University Teaching Hospital (CHUK)"},
    ).status_code == 403


def test_email_status_and_connection_test_are_admin_only(
    app, client, admin_headers, monkeypatch
):
    assert app.test_client().get("/api/admin/email/status").status_code == 401
    status = client.get("/api/admin/email/status", headers=admin_headers)
    assert status.status_code == 200
    assert status.json["status"] == "not_configured"
    missing_csrf = client.post("/api/admin/email/test", json={})
    assert missing_csrf.status_code == 403

    app.config.update(
        MAIL_SERVER="smtp.gmail.com",
        MAIL_PORT=587,
        MAIL_USE_TLS=True,
        MAIL_USERNAME="healthalert@gmail.com",
        MAIL_PASSWORD="test-app-password",
        MAIL_DEFAULT_SENDER="healthalert@gmail.com",
    )

    class FailedConnection:
        def __init__(self, *_args, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def starttls(self, *, context):
            raise OSError("test connection failure")

    monkeypatch.setattr("app.services.notification_delivery.smtplib.SMTP", FailedConnection)
    failed = client.post(
        "/api/admin/email/test", headers=admin_headers, json={}
    )
    assert failed.status_code == 200
    assert failed.json["status"] == "connection_failed"
    assert "test-app-password" not in failed.get_data(as_text=True)


def test_direct_resource_publication_requires_verification(client, admin_headers):
    response = client.put(
        "/api/admin/beds/rw-chuk",
        headers=admin_headers,
        json={
            "total_beds": 10,
            "occupied_beds": 3,
            "icu_total": 1,
            "icu_occupied": 0,
            "emergency_total": 1,
            "emergency_occupied": 0,
        },
    )
    assert response.status_code == 400
    assert response.json["error"]["code"] == "resource_verification_required"
    public = client.get("/api/beds").json["items"]
    assert next(row for row in public if row["hospital_id"] == "rw-chuk")[
        "report_status"
    ] == "not_reported"


def test_admin_can_update_source_checked_hospital_and_audit_event(client, admin_headers):
    response = client.put(
        "/api/admin/hospitals/rw-chuk",
        headers=admin_headers,
        json={
            "name": "Kigali University Teaching Hospital (CHUK)",
            "facility_type": "University Teaching Hospital",
            "district": "Nyarugenge",
            "sector": "Nyarugenge",
            "cell": "Kiyovu",
            "website": "https://chuk.rw/",
            "source_url": "https://www.moh.gov.rw/affiliates-teaching-hospitals/hospitals",
            "source_checked": True,
            "contact_phone": "+250 731 117 822",
            "contact_label": "Emergency team",
            "contact_source_url": "https://www.chuk.rw/service",
        },
    )
    assert response.status_code == 200
    assert response.json["hospital"]["source_checked_at"]
    assert response.json["hospital"]["contact_phone"] == "+250 731 117 822"
    audit = client.get("/api/admin/audit")
    assert audit.status_code == 200
    assert audit.json["items"][0]["resource_id"] == "rw-chuk"


def test_hospital_mutation_requires_https_source_and_source_check(client, admin_headers):
    payload = {
        "name": "Test Facility",
        "facility_type": "District Hospital",
        "district": "Gasabo",
        "sector": "Kacyiru",
        "cell": "Kibaza",
        "source_url": "https://www.moh.gov.rw/affiliates-teaching-hospitals/hospitals",
    }
    no_attestation = client.post(
        "/api/admin/hospitals",
        headers=admin_headers,
        json=payload,
    )
    assert no_attestation.status_code == 400
    assert no_attestation.json["error"]["code"] == "source_check_required"
    payload["source_checked"] = True
    payload["source_url"] = "http://example.invalid"
    insecure_source = client.post(
        "/api/admin/hospitals",
        headers=admin_headers,
        json=payload,
    )
    assert insecure_source.status_code == 400
    assert insecure_source.json["error"]["code"] == "invalid_source"


def test_invalid_json_and_non_object_body_return_json_errors(client, admin_headers):
    malformed = client.post(
        "/api/admin/hospitals",
        data="{invalid",
        headers={**admin_headers, "Content-Type": "application/json"},
    )
    assert malformed.status_code == 400
    assert "error" in malformed.json
    wrong_shape = client.post(
        "/api/admin/hospitals", headers=admin_headers, json=["not", "an", "object"]
    )
    assert wrong_shape.status_code == 400
    assert wrong_shape.json["error"]["code"] == "invalid_json_shape"


def test_admin_can_add_source_checked_hospital(client, admin_headers):
    payload = {
        "name": "Test District Hospital",
        "facility_type": "District Hospital",
        "district": "Gasabo",
        "sector": "Kacyiru",
        "cell": "Kibaza",
        "website": "https://www.kacyiruhospital.gov.rw/",
        "source_url": "https://www.moh.gov.rw/affiliates-teaching-hospitals/hospitals",
        "source_checked": True,
    }
    added = client.post("/api/admin/hospitals", headers=admin_headers, json=payload)
    assert added.status_code == 201
    assert added.json["hospital"]["name"] == "Test District Hospital"
    assert added.json["hospital"]["source_url"].startswith("https://")
    duplicate = client.post(
        "/api/admin/hospitals",
        headers=admin_headers,
        json={**payload, "name": " TEST district hospital "},
    )
    assert duplicate.status_code == 409
    assert duplicate.json["error"]["code"] == "duplicate_facility"


def test_admin_resource_updates_store_computed_availability_and_actor(client, admin_headers):
    beds = client.put(
        "/api/admin/beds/rw-chuk",
        headers=admin_headers,
        json={
            "total_beds": 100,
            "occupied_beds": 70,
            "icu_total": 10,
            "icu_occupied": 8,
            "emergency_total": 10,
            "emergency_occupied": 5,
            "verified": True,
            "verification_note": "Verified test resource report",
        },
    )
    assert beds.status_code == 200
    assert beds.json["beds"]["available_beds"] == 30
    assert beds.json["beds"]["updated_by"] == "admin@healthalert.rw"
    assert beds.json["beds"]["last_updated"]

    staff = client.put(
        "/api/admin/medical-staff/rw-chuk",
        headers=admin_headers,
        json={
            "doctors_on_duty": 10,
            "nurses_on_duty": 20,
            "specialists_on_duty": 3,
            "departments": [
                {
                    "name": "Emergency",
                    "doctors_on_duty": 4,
                    "nurses_on_duty": 8,
                    "specialists_on_duty": 2,
                    "shift": "Day",
                }
            ],
            "verified": True,
            "verification_note": "Verified test staffing report",
        },
    )
    assert staff.status_code == 200
    assert staff.json["medical_staff"]["updated_by"] == "admin@healthalert.rw"

    ambulances = client.put(
        "/api/admin/ambulances/rw-chuk",
        headers=admin_headers,
        json={
            "total_ambulances": 5,
            "available": 2,
            "responding": 2,
            "maintenance": 1,
            "verified": True,
            "verification_note": "Verified test ambulance report",
        },
    )
    assert ambulances.status_code == 200
    assert ambulances.json["ambulances"]["updated_by"] == "admin@healthalert.rw"
    assert client.get("/api/beds").json["items"][8]["available_beds"] == 30


def test_resource_updates_reject_inconsistent_counts(client, admin_headers):
    over_capacity = client.put(
        "/api/admin/beds/rw-chuk",
        headers=admin_headers,
        json={
            "total_beds": 4,
            "occupied_beds": 5,
            "icu_total": 0,
            "icu_occupied": 0,
            "emergency_total": 0,
            "emergency_occupied": 0,
            "verified": True,
            "verification_note": "Verified test resource report",
        },
    )
    assert over_capacity.status_code == 400
    assert over_capacity.json["error"]["code"] == "occupied_exceeds_total"
    mismatched_fleet = client.put(
        "/api/admin/ambulances/rw-chuk",
        headers=admin_headers,
        json={
            "total_ambulances": 3,
            "available": 1,
            "responding": 1,
            "maintenance": 0,
            "verified": True,
            "verification_note": "Verified test ambulance report",
        },
    )
    assert mismatched_fleet.status_code == 400
    assert mismatched_fleet.json["error"]["code"] == "ambulance_totals_mismatch"


def test_admin_contact_requires_source_check_attestation(client, admin_headers):
    payload = {
        "name": "Rwanda emergency services",
        "category": "Emergency",
        "number": "112",
        "source_url": "https://www.gov.rw/emergency",
    }
    response = client.post(
        "/api/admin/emergency-contacts", headers=admin_headers, json=payload
    )
    assert response.status_code == 400
    payload["source_checked"] = True
    response = client.post(
        "/api/admin/emergency-contacts", headers=admin_headers, json=payload
    )
    assert response.status_code == 201
    assert response.json["contact"]["source_check_attested"] is True
