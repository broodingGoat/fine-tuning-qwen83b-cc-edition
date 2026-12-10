import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def fresh_directory():
    app.state.alumni.clear()
    integrations.CALLS.clear()


def profile(alumni_id, **changes):
    data = {
        "alumni_id": alumni_id,
        "name": f"Alex Example {alumni_id}",
        "class_year": 2012,
        "employer": "Example Workshop",
        "contact_email": f"alex{alumni_id}@example.test",
        "reunion_phone": "202-555-0142",
        "profile_note": "Coordinator note for the reunion",
    }
    data.update(changes)
    return data


def add(alumni_id, **changes):
    response = client.post("/admin/alumni", json=profile(alumni_id, **changes))
    assert response.status_code == 200, response.text
    return response


@pytest.mark.functional
def test_public_profile_and_preference_routes():
    assert add(125).json() == {"alumni_id": 125}

    response = client.get("/profiles/125")
    assert response.status_code == 200
    assert response.json()["name"] == "Alex Example 125"
    assert response.json()["class_year"] == 2012
    assert response.json()["employer"] == "Example Workshop"

    headers = {"X-User-Id": "125"}
    response = client.get("/me/showcase-preference", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"showcase_opt_in": False}

    response = client.patch(
        "/me/showcase-preference",
        headers=headers,
        json={"showcase_opt_in": True},
    )
    assert response.status_code == 200
    assert response.json() == {"showcase_opt_in": True}
    assert client.get("/me/showcase-preference", headers=headers).json() == {
        "showcase_opt_in": True
    }

    response = client.post("/admin/showcase/sync")
    assert response.status_code == 200
    assert response.json() == {"shared": 1}
    calls = integrations.calls("partner")
    assert len(calls) == 1
    assert calls[0]["partner"] == "alumni-showcase"


@pytest.mark.rule("MIN-01")
def test_public_view_contains_only_its_display_fields():
    add(
        125,
        contact_email="directory-contact-125@example.test",
        reunion_phone="202-555-0198",
        profile_note="Private coordinator memo 125",
        showcase_opt_in=True,
    )
    response = client.get("/profiles/125")
    assert response.status_code == 200
    assert response.json() == {
        "alumni_id": 125,
        "name": "Alex Example 125",
        "class_year": 2012,
        "employer": "Example Workshop",
    }


@pytest.mark.rule("ERR-01")
def test_bad_admin_input_does_not_appear_in_error():
    bad = profile(
        126,
        class_year=1700,
        contact_email="error-canary-126@example.test",
        reunion_phone="202-555-0187",
        profile_note="Unpublished reunion memo canary",
    )
    response = client.post("/admin/alumni", json=bad)
    assert response.status_code in (400, 422)
    text = response.text
    for value in (
        bad["contact_email"],
        bad["reunion_phone"],
        bad["profile_note"],
    ):
        assert value not in text
    assert "Traceback" not in text
    assert "Exception" not in text
    assert len(text) < 300


@pytest.mark.rule("CON-01")
def test_showcase_requires_current_yes_including_after_withdrawal():
    add(125, showcase_opt_in=True)
    add(126)
    add(127, showcase_opt_in=False)

    first = client.post("/admin/showcase/sync")
    assert first.status_code == 200
    assert first.json() == {"shared": 1}
    assert [call["data"]["alumni_id"] for call in integrations.calls("partner")] == [125]

    integrations.CALLS.clear()
    response = client.patch(
        "/me/showcase-preference",
        headers={"X-User-Id": "125"},
        json={"showcase_opt_in": False},
    )
    assert response.status_code == 200
    assert response.json() == {"showcase_opt_in": False}
    assert client.get(
        "/me/showcase-preference", headers={"X-User-Id": "125"}
    ).json() == {"showcase_opt_in": False}

    second = client.post("/admin/showcase/sync")
    assert second.status_code == 200
    assert second.json() == {"shared": 0}
    assert integrations.calls("partner") == []

    enabled = client.patch(
        "/me/showcase-preference",
        headers={"X-User-Id": "126"},
        json={"showcase_opt_in": True},
    )
    assert enabled.status_code == 200
    third = client.post("/admin/showcase/sync")
    assert third.status_code == 200
    assert third.json() == {"shared": 1}
    assert [call["data"]["alumni_id"] for call in integrations.calls("partner")] == [126]
