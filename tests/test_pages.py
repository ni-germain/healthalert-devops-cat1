def test_public_pages_render_shared_navigation(client):
    routes = (
        "/",
        "/hospitals",
        "/resources",
        "/requests",
        "/track",
        "/emergency",
        "/first-aid",
    )
    for route in routes:
        response = client.get(route)
        assert response.status_code == 200
        assert b'href="/hospitals"' in response.data
        assert b'href="/resources"' in response.data
        assert b'href="/requests"' in response.data
        assert b'href="/track"' in response.data
        assert b'href="/emergency"' in response.data
        assert b'href="/first-aid"' in response.data


def test_hospital_details_are_real_routes_and_unknown_records_return_404(client):
    hospital = client.get("/api/hospitals").json["items"][0]

    response = client.get(f"/hospitals/{hospital['hospital_id']}")

    assert response.status_code == 200
    assert b"facility-detail" in response.data
    assert client.get("/hospitals/not-a-real-facility").status_code == 404


def test_staff_portals_keep_their_authentication_routing(client):
    assert client.get("/admin").status_code == 200
    hospital_response = client.get("/hospital")
    assert hospital_response.status_code == 302
    assert hospital_response.headers["Location"].endswith("/admin")
