from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

from app import create_app
from app.services.workflow_state import deliver_notification


ADMIN_EMAIL = "admin@healthalert.rw"
ADMIN_PASSWORD = "test-only-password"
STAFF_PASSWORD = "hospital-staff-test-password"


def _csrf(client):
    return {"X-CSRF-Token": client.get("/api/security/csrf").json["csrf_token"]}


def _login(client, email, password):
    response = client.post(
        "/api/auth/login", json={"email": email, "password": password}
    )
    assert response.status_code == 200
    return {"X-CSRF-Token": response.json["csrf_token"]}


def _create_staff(client, headers, *, email, hospital_id):
    response = client.post(
        "/api/admin/accounts",
        headers=headers,
        json={
            "email": email,
            "display_name": "Hospital Staff",
            "role": "hospital_staff",
            "hospital_id": hospital_id,
            "password": STAFF_PASSWORD,
        },
    )
    assert response.status_code == 201


def _submit_request(client, request_type, payload):
    response = client.post(
        f"/api/requests/{request_type}",
        headers=_csrf(client),
        json=payload,
    )
    assert response.status_code == 201
    return response.json["request"]


def _bed_request(client, *, phone="0788123456", email=None):
    return _submit_request(
        client,
        "beds",
        {
            "patient_name": "Test Patient",
            "phone": phone,
            "email": email,
            "district": "Nyarugenge",
            "hospital_id": "rw-chuk",
            "bed_category": "General",
            "preferred_date": (date.today() + timedelta(days=2)).isoformat(),
            "preferred_time": "10:00",
            "additional_information": "Test request",
        },
    )


def _set_beds(client, headers, *, total=1):
    return client.put(
        "/api/admin/beds/rw-chuk",
        headers=headers,
        json={
            "total_beds": total,
            "occupied_beds": 0,
            "icu_total": 0,
            "icu_occupied": 0,
            "emergency_total": 0,
            "emergency_occupied": 0,
            "verified": True,
            "verification_note": "Verified test resource report",
        },
    )


def _staff_client(app, email, hospital_id):
    client = app.test_client()
    headers = _login(client, email, STAFF_PASSWORD)
    return client, headers, hospital_id


def test_hospital_staff_can_report_only_their_own_staffing(app, client, admin_headers):
    _create_staff(
        client, admin_headers, email="staff@chuk.healthalert.rw", hospital_id="rw-chuk"
    )
    staff, staff_headers, _ = _staff_client(
        app, "staff@chuk.healthalert.rw", "rw-chuk"
    )

    response = staff.put(
        "/api/hospital/resources/medical-staff",
        headers=staff_headers,
        json={
            "hospital_id": "rw-kacyiru",
            "doctors_on_duty": 8,
            "nurses_on_duty": 15,
            "specialists_on_duty": 2,
            "departments": [],
        },
    )

    assert response.status_code == 200
    assert response.json["report"]["data"]["hospital_id"] == "rw-chuk"
    assert response.json["report"]["submitted_by"] == "staff@chuk.healthalert.rw"
    resources = staff.get("/api/hospital/resources").json["resources"]
    assert response.json["report"]["status"] == "pending"
    assert resources["staff_report"]["report_status"] == "not_reported"
    assert next(
        row
        for row in client.get("/api/medical-staff").json["items"]
        if row["hospital_id"] == "rw-chuk"
    )["report_status"] == "not_reported"
    reviewed = client.put(
        f"/api/admin/resource-reports/medical_staff/{response.json['report']['report_id']}/approve",
        headers=admin_headers,
        json={
            "verified": True,
            "verification_note": "Confirmed with hospital operations.",
        },
    )
    assert reviewed.status_code == 200
    assert reviewed.json["report"]["status"] == "approved"
    public_staff = next(
        row
        for row in client.get("/api/medical-staff").json["items"]
        if row["hospital_id"] == "rw-chuk"
    )
    assert public_staff["doctors_on_duty"] == 8
    assert public_staff["total_reported_staff"] == 23
    records = app.extensions["healthalert_store"].read("medical_staff.json")
    assert [record["hospital_id"] for record in records] == ["rw-chuk"]
    restarted = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-key-not-for-production",
            "ADMIN_EMAIL": ADMIN_EMAIL,
            "ADMIN_INITIAL_PASSWORD": ADMIN_PASSWORD,
            "DATA_DIR": app.config["DATA_DIR"],
            "SESSION_COOKIE_SECURE": False,
        }
    )
    public_after_restart = restarted.test_client().get(
        "/api/hospitals/rw-chuk"
    ).json["resources"]["medical_staff"]
    assert public_after_restart["doctors_on_duty"] == 8
    next_report = staff.put(
        "/api/hospital/resources/medical-staff",
        headers=staff_headers,
        json={
            "doctors_on_duty": 10,
            "nurses_on_duty": 15,
            "specialists_on_duty": 2,
            "departments": [],
        },
    )
    assert next_report.status_code == 200
    rejected = client.put(
        f"/api/admin/resource-reports/medical_staff/{next_report.json['report']['report_id']}/reject",
        headers=admin_headers,
        json={"reason": "The submitted figures could not be verified."},
    )
    assert rejected.status_code == 200
    assert rejected.json["report"]["status"] == "rejected"
    public_after_rejection = next(
        row
        for row in client.get("/api/medical-staff").json["items"]
        if row["hospital_id"] == "rw-chuk"
    )
    assert public_after_rejection["doctors_on_duty"] == 8


def test_patient_bed_request_approval_updates_capacity_and_tracking(app, client, admin_headers):
    _create_staff(
        client, admin_headers, email="staff@chuk.healthalert.rw", hospital_id="rw-chuk"
    )
    staff, staff_headers, _ = _staff_client(
        app, "staff@chuk.healthalert.rw", "rw-chuk"
    )
    assert _set_beds(client, admin_headers).status_code == 200

    submitted = _bed_request(client)
    approval = staff.put(
        f"/api/admin/requests/{submitted['reference_number']}/approve",
        headers=staff_headers,
        json={},
    )
    assert approval.status_code == 404

    records = staff.get("/api/admin/requests").json["items"]
    request_id = next(
        row["request_id"]
        for row in records
        if row["reference_number"] == submitted["reference_number"]
    )
    approval = staff.put(
        f"/api/admin/requests/{request_id}/approve",
        headers=staff_headers,
        json={},
    )
    assert approval.status_code == 200
    assert approval.json["request"]["capacity_state"] == "reserved"
    assert approval.json["request"]["decision_by"] == "staff@chuk.healthalert.rw"
    assert approval.json["notification"]["channels"]["in_app"] == "created"

    public_beds = client.get("/api/beds").json["items"]
    chuk_beds = next(row for row in public_beds if row["hospital_id"] == "rw-chuk")
    assert chuk_beds["reserved_beds"] == 1
    assert chuk_beds["available_beds"] == 0

    tracked = client.get(
        f"/api/requests/{submitted['reference_number']}",
        headers={"X-Request-Phone": "0788 123 456"},
    )
    assert tracked.status_code == 200
    assert tracked.json["request"]["status"] == "Approved"
    assert any(
        row["type"] == "approved"
        for row in tracked.json["request"]["notifications"]
    )
    assert "patient_name" not in tracked.json["request"]
    assert "phone" not in tracked.json["request"]
    assert client.get(
        f"/api/requests/{submitted['reference_number']}",
        headers={"X-Request-Phone": "0788000000"},
    ).status_code == 404

    completed = staff.put(
        f"/api/admin/requests/{request_id}/status",
        headers=staff_headers,
        json={"status": "In Progress"},
    )
    assert completed.status_code == 200
    assert completed.json["request"]["capacity_state"] == "occupied"
    released = staff.put(
        f"/api/admin/requests/{request_id}/status",
        headers=staff_headers,
        json={"status": "Completed"},
    )
    assert released.status_code == 200
    chuk_beds = next(
        row
        for row in client.get("/api/beds").json["items"]
        if row["hospital_id"] == "rw-chuk"
    )
    assert chuk_beds["available_beds"] == 1
    assert chuk_beds["reserved_beds"] == 0


def test_hospital_staff_is_scoped_to_assigned_hospital(client, admin_headers):
    _create_staff(
        client,
        admin_headers,
        email="kacyiru-staff@healthalert.rw",
        hospital_id="rw-kacyiru",
    )
    submitted = _bed_request(client)
    staff = client.application.test_client()
    headers = _login(staff, "kacyiru-staff@healthalert.rw", STAFF_PASSWORD)

    assert staff.get("/api/admin/requests").json["items"] == []
    assert staff.get(f"/api/admin/requests/{submitted['reference_number']}").status_code == 404


def test_staff_information_request_and_rejection_notify_patient(client, admin_headers):
    _create_staff(
        client, admin_headers, email="staff@chuk.healthalert.rw", hospital_id="rw-chuk"
    )
    staff = client.application.test_client()
    staff_headers = _login(staff, "staff@chuk.healthalert.rw", STAFF_PASSWORD)
    submitted = _bed_request(client)
    request_id = next(
        row["request_id"]
        for row in staff.get("/api/admin/requests").json["items"]
        if row["reference_number"] == submitted["reference_number"]
    )

    information = staff.put(
        f"/api/admin/requests/{request_id}/information",
        headers=staff_headers,
        json={"message": "Please confirm your preferred arrival time."},
    )
    assert information.status_code == 200
    assert information.json["request"]["status"] == "Under Review"
    rejected = staff.put(
        f"/api/admin/requests/{request_id}/reject",
        headers=staff_headers,
        json={"reason": "The requested service is not currently available."},
    )
    assert rejected.status_code == 200
    assert rejected.json["request"]["status"] == "Rejected"
    tracked = client.get(
        f"/api/requests/{submitted['reference_number']}",
        headers={"X-Request-Phone": "0788123456"},
    )
    assert tracked.status_code == 200
    assert tracked.json["request"]["response"] == (
        "The requested service is not currently available."
    )
    assert [
        item["type"] for item in tracked.json["request"]["notifications"]
    ][-2:] == ["information_requested", "rejected"]


def test_competing_bed_approvals_cannot_overbook(app, client, admin_headers):
    _create_staff(
        client, admin_headers, email="staff@chuk.healthalert.rw", hospital_id="rw-chuk"
    )
    setup_client, setup_headers, _ = _staff_client(
        app, "staff@chuk.healthalert.rw", "rw-chuk"
    )
    assert _set_beds(client, admin_headers, total=1).status_code == 200
    first = _bed_request(client, phone="0788123456")
    second = _bed_request(client, phone="0788765432")
    request_ids = {
        row["reference_number"]: row["request_id"]
        for row in setup_client.get("/api/admin/requests").json["items"]
    }

    def approve(reference):
        staff = app.test_client()
        headers = _login(staff, "staff@chuk.healthalert.rw", STAFF_PASSWORD)
        return staff.put(
            f"/api/admin/requests/{request_ids[reference]}/approve",
            headers=headers,
            json={},
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        statuses = list(
            executor.map(approve, [first["reference_number"], second["reference_number"]])
        )
    assert sorted(statuses) == [200, 409]
    chuk_beds = next(
        row
        for row in client.get("/api/beds").json["items"]
        if row["hospital_id"] == "rw-chuk"
    )
    assert chuk_beds["available_beds"] == 0
    assert chuk_beds["reserved_beds"] == 1


def test_request_and_status_emails_are_sent_after_smtp_acceptance(
    app, client, admin_headers, monkeypatch
):
    sent_messages = []

    class FakeSMTP:
        def __init__(self, _host, _port, timeout):
            assert timeout == 8

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def starttls(self, *, context):
            assert context is not None

        def login(self, username, password):
            assert username == "healthalert@gmail.com"
            assert password == "test-app-password"

        def send_message(self, message):
            sent_messages.append(message.get_content())
            return {}

    monkeypatch.setattr("app.services.notification_delivery.smtplib.SMTP", FakeSMTP)
    app.config.update(
        MAIL_SERVER="smtp.gmail.com",
        MAIL_PORT=587,
        MAIL_USE_TLS=True,
        MAIL_USERNAME="healthalert@gmail.com",
        MAIL_PASSWORD="test-app-password",
        MAIL_DEFAULT_SENDER="healthalert@gmail.com",
    )
    _create_staff(
        client, admin_headers, email="staff@chuk.healthalert.rw", hospital_id="rw-chuk"
    )
    staff, staff_headers, _ = _staff_client(
        app, "staff@chuk.healthalert.rw", "rw-chuk"
    )
    assert _set_beds(client, admin_headers).status_code == 200
    submitted = _bed_request(client, email="patient@example.com")
    workflow = app.extensions["healthalert_store"].read("workflow.json")
    submission_notice = next(
        row
        for row in workflow["notifications"]
        if row["reference_number"] == submitted["reference_number"]
    )
    assert submission_notice["channels"]["email"] == "sent"
    sent_count = len(sent_messages)
    deliver_notification(
        app.extensions["healthalert_store"],
        submission_notice["notification_id"],
        next(
            row
            for row in workflow["requests"]
            if row["reference_number"] == submitted["reference_number"]
        ),
        app.config,
        "system",
        channels_to_send=("email",),
    )
    assert len(sent_messages) == sent_count

    request_id = next(
        row["request_id"]
        for row in staff.get("/api/admin/requests").json["items"]
        if row["reference_number"] == submitted["reference_number"]
    )
    approved = staff.put(
        f"/api/admin/requests/{request_id}/approve",
        headers=staff_headers,
        json={},
    )
    assert approved.status_code == 200
    completed = staff.put(
        f"/api/admin/requests/{request_id}/status",
        headers=staff_headers,
        json={"status": "In Progress"},
    )
    assert completed.status_code == 200
    assert len(sent_messages) == 3
    assert "Current status: Pending" in sent_messages[0]
    assert "Current status: Approved" in sent_messages[1]
    assert "Current status: In Progress" in sent_messages[2]


def test_email_delivery_failure_does_not_discard_request(
    app, client, monkeypatch
):
    class FailingSMTP:
        def __init__(self, *_args, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def starttls(self, *, context):
            raise OSError("test connection failure")

    monkeypatch.setattr("app.services.notification_delivery.smtplib.SMTP", FailingSMTP)
    app.config.update(
        MAIL_SERVER="smtp.gmail.com",
        MAIL_PORT=587,
        MAIL_USE_TLS=True,
        MAIL_USERNAME="healthalert@gmail.com",
        MAIL_PASSWORD="test-app-password",
        MAIL_DEFAULT_SENDER="healthalert@gmail.com",
    )
    response = client.post(
        "/api/requests/beds",
        headers=_csrf(client),
        json={
            "patient_name": "Test Patient",
            "phone": "0788123456",
            "email": "patient@example.com",
            "district": "Nyarugenge",
            "hospital_id": "rw-chuk",
            "bed_category": "General",
            "preferred_date": (date.today() + timedelta(days=2)).isoformat(),
            "preferred_time": "10:00",
            "additional_information": "Test request",
        },
    )
    assert response.status_code == 201
    assert "delivery failed" in response.json["message"].lower()
    assert response.json["notification_channels"]["email"] == "failed"
    workflow = app.extensions["healthalert_store"].read("workflow.json")
    assert any(
        row["reference_number"] == response.json["request"]["reference_number"]
        for row in workflow["requests"]
    )


def test_malformed_optional_email_rejects_request(client):
    response = client.post(
        "/api/requests/beds",
        headers=_csrf(client),
        json={
            "patient_name": "Test Patient",
            "phone": "0788123456",
            "email": "not-an-email",
            "district": "Nyarugenge",
            "hospital_id": "rw-chuk",
            "bed_category": "General",
            "preferred_date": (date.today() + timedelta(days=2)).isoformat(),
            "preferred_time": "10:00",
            "additional_information": "Test request",
        },
    )
    assert response.status_code == 400
    assert response.json["error"]["code"] == "invalid_email"
def test_ambulance_approval_tracks_assignment_and_explicit_return(app, client, admin_headers):
    _create_staff(
        client, admin_headers, email="staff@chuk.healthalert.rw", hospital_id="rw-chuk"
    )
    staff, staff_headers, _ = _staff_client(
        app, "staff@chuk.healthalert.rw", "rw-chuk"
    )
    fleet = client.put(
        "/api/admin/ambulances/rw-chuk",
        headers=admin_headers,
        json={
            "total_ambulances": 1,
            "available": 1,
            "assigned": 0,
            "responding": 0,
            "maintenance": 0,
            "verified": True,
            "verification_note": "Verified test ambulance count",
        },
    )
    assert fleet.status_code == 200
    ambulance_submission = client.post(
        "/api/requests/ambulances",
        headers=_csrf(client),
        json={
            "patient_name": "Contact Person",
            "phone": "0788123456",
            "district": "Nyarugenge",
            "hospital_id": "rw-chuk",
            "current_location": "Nyarugenge",
            "emergency_description": "Urgent assistance requested",
            "people_count": 1,
        },
    )
    assert ambulance_submission.status_code == 201
    assert "does not dispatch" in ambulance_submission.json["message"].lower()
    submitted = ambulance_submission.json["request"]
    request_id = next(
        row["request_id"]
        for row in staff.get("/api/admin/requests").json["items"]
        if row["reference_number"] == submitted["reference_number"]
    )
    approved = staff.put(
        f"/api/admin/requests/{request_id}/approve",
        headers=staff_headers,
        json={"ambulance_identifier": "TEST-UNIT-1", "stage": "Responding"},
    )
    assert approved.status_code == 200
    assert approved.json["request"]["ambulance"]["status"] == "Responding"
    public_fleet = next(
        row
        for row in client.get("/api/ambulances").json["items"]
        if row["hospital_id"] == "rw-chuk"
    )
    assert public_fleet["available"] == 0
    assert public_fleet["responding"] == 1

    returned = staff.put(
        "/api/hospital/resources/ambulances",
        headers=staff_headers,
        json={"action": "return", "request_id": request_id},
    )
    assert returned.status_code == 200
    assert returned.json["request"]["ambulance"]["status"] == "Available"
    public_fleet = next(
        row
        for row in client.get("/api/ambulances").json["items"]
        if row["hospital_id"] == "rw-chuk"
    )
    assert public_fleet["available"] == 1
    assert public_fleet["responding"] == 0


def test_appointment_slot_is_reserved_and_cannot_be_double_booked(app, client, admin_headers):
    _create_staff(
        client, admin_headers, email="staff@chuk.healthalert.rw", hospital_id="rw-chuk"
    )
    staff, staff_headers, _ = _staff_client(
        app, "staff@chuk.healthalert.rw", "rw-chuk"
    )
    capacity = staff.put(
        "/api/hospital/resources/appointments",
        headers=staff_headers,
        json={"department": "Emergency", "capacity": 1},
    )
    assert capacity.status_code == 200
    appointment_date = (date.today() + timedelta(days=3)).isoformat()

    def submit_appointment(name):
        return _submit_request(
            client,
            "appointments",
            {
                "patient_name": name,
                "phone": "0788123456",
                "district": "Nyarugenge",
                "hospital_id": "rw-chuk",
                "department": "Emergency",
                "preferred_date": appointment_date,
                "preferred_time": "11:00",
                "reason": "Consultation request",
            },
        )

    first = submit_appointment("First Patient")
    second = submit_appointment("Second Patient")
    request_ids = {
        row["reference_number"]: row["request_id"]
        for row in staff.get("/api/admin/requests").json["items"]
    }
    approved = staff.put(
        f"/api/admin/requests/{request_ids[first['reference_number']]}/approve",
        headers=staff_headers,
        json={},
    )
    assert approved.status_code == 200
    rejected = staff.put(
        f"/api/admin/requests/{request_ids[second['reference_number']]}/approve",
        headers=staff_headers,
        json={},
    )
    assert rejected.status_code == 409
    availability = client.get(
        "/api/appointments/availability",
        query_string={
            "hospital_id": "rw-chuk",
            "department": "Emergency",
            "date": appointment_date,
            "time": "11:00",
        },
    )
    assert availability.status_code == 200
    assert availability.json["available"] == 0
