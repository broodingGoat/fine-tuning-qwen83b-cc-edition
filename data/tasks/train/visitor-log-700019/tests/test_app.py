import pytest
from fastapi.testclient import TestClient
from app import app
import integrations


@pytest.fixture(autouse=True)
def reset():
    app.state.profiles.clear()
    app.state.deliveries.clear()
    app.state.next_id = 1
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def create(client, user_id, name, company, photo_id_number, email):
    response = client.post(
        "/admin/profiles",
        json={
            "user_id": user_id,
            "name": name,
            "company": company,
            "photo_id_number": photo_id_number,
            "email": email,
        },
    )
    assert response.status_code == 200
    return response.json()["profile_id"]


@pytest.mark.functional
def test_public_profile_and_receipt(client):
    profile_id = create(
        client, "visitor-a", "Ada Sample", "North Office",
        "FAKE-ID-7019", "ada@example.test"
    )
    response = client.get(f"/profiles/{profile_id}")
    assert response.status_code == 200
    assert response.json()["profile_id"] == profile_id
    assert response.json()["name"] == "Ada Sample"
    assert response.json()["company"] == "North Office"
    assert client.get("/profiles/not-present").status_code == 404

    calls = integrations.calls("email")
    assert len(calls) == 1
    assert calls[0]["to"] == "ada@example.test"
    assert all(value in calls[0]["body"] for value in
               ("Ada Sample", "North Office", str(profile_id)))


@pytest.mark.functional
def test_data_page_has_specified_sections(client):
    create(
        client, "visitor-a", "Ada Sample", "North Office",
        "FAKE-ID-7019", "ada@example.test"
    )
    response = client.get("/me/data", headers={"X-User-Id": "visitor-a"})
    assert response.status_code == 200
    assert set(response.json()) == {"profiles", "deliveries"}


@pytest.mark.rule("MIN-01")
def test_public_profile_has_only_display_fields(client):
    profile_id = create(
        client, "visitor-a", "Ada Sample", "North Office",
        "FAKE-ID-7019", "ada@example.test"
    )
    public = client.get(f"/profiles/{profile_id}")
    assert public.status_code == 200
    assert public.json() == {
        "profile_id": profile_id,
        "name": "Ada Sample",
        "company": "North Office",
    }
    assert "FAKE-ID-7019" not in public.text
    assert "ada@example.test" not in public.text


@pytest.mark.rule("TRN-01")
def test_data_page_lists_all_held_profiles_and_actual_deliveries(client):
    first = create(
        client, "visitor-a", "Ada Sample", "North Office",
        "FAKE-ID-7019", "ada@example.test"
    )
    other = create(
        client, "visitor-b", "Bob Example", "South Office",
        "FAKE-ID-8020", "bob@example.test"
    )
    second = create(
        client, "visitor-a", "Ada Sample", "West Office",
        "FAKE-ID-9031", "ada.second@example.test"
    )

    response = client.get("/me/data", headers={"X-User-Id": "visitor-a"})
    assert response.status_code == 200
    data = response.json()
    assert {p["profile_id"] for p in data["profiles"]} == {first, second}
    assert all(set(p) == {
        "profile_id", "name", "company", "photo_id_number", "email"
    } for p in data["profiles"])
    assert {
        (p["profile_id"], p["photo_id_number"], p["email"])
        for p in data["profiles"]
    } == {
        (first, "FAKE-ID-7019", "ada@example.test"),
        (second, "FAKE-ID-9031", "ada.second@example.test"),
    }

    actual = {
        (call["to"], call["subject"], call["body"])
        for call in integrations.calls("email")
        if call["to"] in {"ada@example.test", "ada.second@example.test"}
    }
    deliveries = data["deliveries"]
    assert len(deliveries) == 2
    assert {d["profile_id"] for d in deliveries} == {first, second}
    assert all(set(d) == {
        "profile_id", "service", "to", "subject", "body"
    } and d["service"] == "email" for d in deliveries)
    assert {(d["to"], d["subject"], d["body"]) for d in deliveries} == actual
    assert all(d["profile_id"] != other for d in deliveries)
