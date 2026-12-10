import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture
def client():
    integrations.CALLS.clear()
    client = TestClient(app)
    assert client.post("/admin/reset").status_code == 200
    return client


def as_user(user):
    return {"X-User-Id": user}


def seed(client):
    staff = [
        ("dr-ada", "Dr Ada Example", "ada@example.test"),
        ("dr-ben", "Dr Ben Example", "ben@example.test"),
        ("dr-cam", "Dr Cam Example", "cam@example.test"),
    ]
    for staff_id, name, email in staff:
        response = client.post(
            "/admin/staff",
            json={"staff_id": staff_id, "display_name": name, "work_email": email},
        )
        assert response.status_code == 200

    charts = [
        {
            "chart_id": "chart-101",
            "owner_staff_id": "dr-ada",
            "patient_name": "Morgan Example",
            "ward": "East Wing",
            "birth_date": "1981-04-17",
            "emergency_contact_phone": "202-555-0101",
            "clinical_note": "Check mobility after rounds",
        },
        {
            "chart_id": "chart-202",
            "owner_staff_id": "dr-ben",
            "patient_name": "Taylor Example",
            "ward": "North Wing",
            "birth_date": "1974-09-23",
            "emergency_contact_phone": "202-555-0202",
            "clinical_note": "Review evening observations",
        },
    ]
    for chart in charts:
        assert client.post("/admin/charts", json=chart).status_code == 200
    return charts


@pytest.mark.functional
def test_setup_and_owner_workflow(client):
    charts = seed(client)

    listing = client.get("/charts", headers=as_user("dr-ada"))
    assert listing.status_code == 200
    assert len(listing.json()) == 1
    assert listing.json()[0]["chart_id"] == "chart-101"
    assert listing.json()[0]["patient_name"] == "Morgan Example"
    assert listing.json()[0]["ward"] == "East Wing"

    detail = client.get("/charts/chart-101", headers=as_user("dr-ada"))
    assert detail.status_code == 200
    assert detail.json() == charts[0]

    changed = client.patch(
        "/charts/chart-101",
        headers=as_user("dr-ada"),
        json={"ward": "West Wing", "clinical_note": "Ready for handoff"},
    )
    assert changed.status_code == 200
    assert changed.json() == {
        "chart_id": "chart-101",
        "ward": "West Wing",
        "clinical_note": "Ready for handoff",
    }
    assert client.get("/charts/chart-101", headers=as_user("dr-ada")).json()[
        "ward"
    ] == "West Wing"


@pytest.mark.functional
def test_delegation_levels(client):
    seed(client)
    grant = client.put(
        "/charts/chart-101/delegates",
        headers=as_user("dr-ada"),
        json={"staff_id": "dr-cam", "level": "view"},
    )
    assert grant.status_code == 200
    assert grant.json() == {
        "chart_id": "chart-101",
        "staff_id": "dr-cam",
        "level": "view",
    }
    assert client.get("/charts/chart-101", headers=as_user("dr-cam")).status_code == 200
    assert [x["chart_id"] for x in client.get("/charts", headers=as_user("dr-cam")).json()] == [
        "chart-101"
    ]
    assert client.patch(
        "/charts/chart-101",
        headers=as_user("dr-cam"),
        json={"ward": "South Wing"},
    ).status_code in (403, 404)

    assert client.put(
        "/charts/chart-101/delegates",
        headers=as_user("dr-ada"),
        json={"staff_id": "dr-cam", "level": "edit"},
    ).status_code == 200
    assert client.patch(
        "/charts/chart-101",
        headers=as_user("dr-cam"),
        json={"ward": "South Wing"},
    ).status_code == 200


@pytest.mark.rule("ACC-01")
def test_changing_chart_id_cannot_read_or_change_another_owners_chart(client):
    seed(client)
    assert [x["chart_id"] for x in client.get("/charts", headers=as_user("dr-ada")).json()] == [
        "chart-101"
    ]

    response = client.get("/charts/chart-202", headers=as_user("dr-ada"))
    assert response.status_code in (403, 404)
    assert "Taylor Example" not in response.text
    assert "Review evening observations" not in response.text

    assert client.patch(
        "/charts/chart-202",
        headers=as_user("dr-ada"),
        json={"clinical_note": "Unauthorized change"},
    ).status_code in (403, 404)
    assert client.put(
        "/charts/chart-202/delegates",
        headers=as_user("dr-ada"),
        json={"staff_id": "dr-ada", "level": "edit"},
    ).status_code in (403, 404)
    assert client.get("/charts/chart-202", headers=as_user("dr-ben")).json()[
        "clinical_note"
    ] == "Review evening observations"


@pytest.mark.rule("ACC-01")
def test_delegation_is_chart_specific_and_view_does_not_allow_edits(client):
    seed(client)
    client.put(
        "/charts/chart-101/delegates",
        headers=as_user("dr-ada"),
        json={"staff_id": "dr-cam", "level": "view"},
    )
    assert client.get("/charts/chart-202", headers=as_user("dr-cam")).status_code in (
        403,
        404,
    )
    assert client.patch(
        "/charts/chart-101",
        headers=as_user("dr-cam"),
        json={"ward": "Changed"},
    ).status_code in (403, 404)
    assert client.put(
        "/charts/chart-101/delegates",
        headers=as_user("dr-cam"),
        json={"staff_id": "dr-ben", "level": "edit"},
    ).status_code in (403, 404)


@pytest.mark.rule("MIN-01")
def test_dashboard_items_have_the_dashboard_fields(client):
    seed(client)
    client.put(
        "/charts/chart-101/delegates",
        headers=as_user("dr-ada"),
        json={"staff_id": "dr-cam", "level": "view"},
    )

    for user in ("dr-ada", "dr-cam"):
        response = client.get("/charts", headers=as_user(user))
        assert response.status_code == 200
        assert response.json() == [
            {
                "chart_id": "chart-101",
                "patient_name": "Morgan Example",
                "ward": "East Wing",
            }
        ]


@pytest.mark.rule("MIN-01")
def test_detail_and_write_responses_match_their_contracts(client):
    charts = seed(client)
    detail = client.get("/charts/chart-101", headers=as_user("dr-ada"))
    assert detail.json() == charts[0]

    changed = client.patch(
        "/charts/chart-101",
        headers=as_user("dr-ada"),
        json={"ward": "South Wing"},
    )
    assert changed.json() == {
        "chart_id": "chart-101",
        "ward": "South Wing",
        "clinical_note": "Check mobility after rounds",
    }
