def test_health_endpoint_reports_source_and_record_count(client, app):
    response = client.get("/api/health")
    hospitals = app.extensions["healthalert_store"].read("hospitals.json")
    assert response.status_code == 200
    assert response.json["status"] == "ok"
    assert response.json["facilities_loaded"] == len(hospitals)
    assert response.json["hospitals_loaded"] == sum(
        "hospital" in row["facility_type"].casefold() for row in hospitals
    )
    assert response.json["source_url"] == "https://www.moh.gov.rw/affiliates-teaching-hospitals/hospitals"


def test_hospital_directory_search_and_detail(client):
    response = client.get("/api/hospitals?q=Kacyiru%20District&district=Gasabo")
    assert response.status_code == 200
    assert response.json["count"] == 1
    hospital = response.json["items"][0]
    assert hospital["name"] == "Kacyiru District Hospital"
    assert hospital["sector"] == "Kacyiru"
    assert hospital["source_url"].startswith("https://")
    detail = client.get(f"/api/hospitals/{hospital['hospital_id']}")
    assert detail.status_code == 200
    assert detail.json["hospital"]["website"] == "https://www.kacyiruhospital.gov.rw/"
    assert client.get("/api/hospitals/not-a-hospital").status_code == 404


def test_directory_summary_and_filtering(client, app):
    hospitals = app.extensions["healthalert_store"].read("hospitals.json")
    summary = client.get("/api/summary")
    assert summary.status_code == 200
    assert summary.json["facilities"] == len(hospitals)
    assert summary.json["hospitals"] == sum(
        "hospital" in row["facility_type"].casefold() for row in hospitals
    )
    assert summary.json["districts"] == 3
    assert summary.json["facility_types"] >= 3
    assert sum(summary.json["district_counts"].values()) == len(hospitals)
    assert client.get("/api/hospitals?district=Gasabo").json["count"] == sum(
        row["district"] == "Gasabo" for row in hospitals
    )
    assert client.get("/api/hospitals?district=Unknown").json["count"] == 0


def test_directory_can_filter_facility_type_and_service_and_sorts_by_name(client):
    clinics = client.get("/api/hospitals?type=General%20Clinic")
    assert clinics.status_code == 200
    assert clinics.json["count"] > 0
    assert all(row["facility_type"] == "General Clinic" for row in clinics.json["items"])

    services = client.get("/api/hospitals?service=Accident%20%26%20Emergency")
    assert services.status_code == 200
    assert [row["hospital_id"] for row in services.json["items"]] == ["rw-chuk"]
    names = [row["name"].casefold() for row in client.get("/api/hospitals").json["items"]]
    assert names == sorted(names)


def test_unreported_resources_are_not_presented_as_zero_or_estimates(client):
    hospitals = client.get("/api/hospitals").json["items"]
    expected_hospital_count = sum("hospital" in row["facility_type"].casefold() for row in hospitals)
    for path in ("/api/beds", "/api/medical-staff", "/api/ambulances"):
        response = client.get(path)
        assert response.status_code == 200
        assert response.json["count"] == expected_hospital_count
        assert all(row["report_status"] == "not_reported" for row in response.json["items"])
    beds = client.get("/api/beds").json["items"][0]
    assert beds["available_beds"] is None
    assert "total_beds" not in beds


def test_search_matches_verified_service_names(client):
    response = client.get("/api/hospitals?q=Accident%20%26%20Emergency")
    assert response.status_code == 200
    assert [row["hospital_id"] for row in response.json["items"]] == ["rw-chuk"]


def test_emergency_information_has_verified_sources(client):
    contacts = client.get("/api/emergency-contacts").json["items"]
    assert {row["number"] for row in contacts} >= {"112", "912", "114"}
    assert all(row["source_url"] == "https://www.gov.rw/emergency" for row in contacts)
    first_aid = client.get("/api/first-aid").json["items"]
    assert {row["category"] for row in first_aid} >= {
        "Bleeding",
        "Burns",
        "Choking",
        "Unconsciousness",
        "Road accidents",
    }
    assert all(row["source_url"].startswith("https://") for row in first_aid)


def test_bed_and_ambulance_requests_reject_non_hospital_providers(client, app):
    facilities = app.extensions["healthalert_store"].read("hospitals.json")
    clinic = next(row for row in facilities if row["facility_type"] == "General Clinic")
    csrf_token = client.get("/api/security/csrf").json["csrf_token"]
    headers = {"X-CSRF-Token": csrf_token}
    payload = {"hospital_id": clinic["hospital_id"], "district": clinic["district"]}

    bed = client.post("/api/requests/beds", json=payload, headers=headers)
    ambulance = client.post("/api/requests/ambulances", json=payload, headers=headers)

    assert bed.status_code == 400
    assert bed.json["error"]["code"] == "hospital_required"
    assert ambulance.status_code == 400
    assert ambulance.json["error"]["code"] == "invalid_hospital"
