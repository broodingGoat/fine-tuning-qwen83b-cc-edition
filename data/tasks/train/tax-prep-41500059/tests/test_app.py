import json
import logging

import integrations
import pytest
from fastapi.testclient import TestClient
from app import app

client = TestClient(app)
FIELDS = {
    "display_name": "Aster Sample",
    "city": "Exampleton",
    "filing_season": 2026,
    "tax_focus": "freelance returns",
    "status": "draft",
    "taxpayer_ssn": "999-59-1234",
    "annual_income": 74591,
    "dependent_count": 2,
    "birth_date": "1988-05-19",
    "contact_email": "aster59@example.test",
    "contact_phone": "202-555-0159",
    "intake_notes": "Canary notes for Aster 59",
}
H = {"X-User-Id": "taxpayer-59"}
DETAIL = ("id", "display_name", "city", "filing_season", "tax_focus",
          "status", "annual_income", "dependent_count")
PUBLIC = ("id", "display_name", "city", "filing_season", "tax_focus")
ADMIN = ("id", "display_name", "filing_season", "status", "dependent_count")


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def create(**changes):
    data = {**FIELDS, **changes}
    response = client.post("/intakes", headers=H, json=data)
    assert response.status_code == 200
    assert isinstance(response.json()["id"], int)
    return response.json()["id"]


@pytest.mark.functional
def test_routes_and_one_field_patch():
    ident = create()
    assert client.get("/profiles", headers=H).json() == {"profiles": []}
    path = f"/intakes/{ident}"
    detail = client.get(path, headers=H)
    assert detail.status_code == 200
    for key in DETAIL:
        assert detail.json()[key] == (ident if key == "id" else FIELDS[key])

    changed = client.patch(path, headers=H, json={"city": "New Exampleton"})
    assert changed.status_code == 200
    for key in DETAIL:
        expected = "New Exampleton" if key == "city" else (
            ident if key == "id" else FIELDS[key])
        assert changed.json()[key] == expected
    assert client.get(path, headers=H).json()["annual_income"] == FIELDS["annual_income"]

    published = client.patch(path, headers=H, json={"status": "published"})
    assert published.status_code == 200
    assert published.json()["status"] == "published"
    listing = client.get("/profiles", headers=H)
    assert listing.status_code == 200
    assert listing.json()["profiles"][0]["id"] == ident
    assert listing.json()["profiles"][0]["display_name"] == FIELDS["display_name"]
    assert listing.json()["profiles"][0]["city"] == "New Exampleton"

    public = client.get(f"/profiles/{ident}", headers=H)
    assert public.status_code == 200
    for key in PUBLIC:
        expected = ident if key == "id" else (
            "New Exampleton" if key == "city" else FIELDS[key])
        assert public.json()[key] == expected

    overview = client.get("/admin/intakes")
    assert overview.status_code == 200
    row = next(row for row in overview.json()["intakes"] if row["id"] == ident)
    for key in ADMIN:
        assert row[key] == (ident if key == "id" else (
            "published" if key == "status" else FIELDS[key]))

    own_data = client.get(f"{path}/your-data", headers=H)
    assert own_data.status_code == 200
    expected_record = {"id": ident, "user_id": H["X-User-Id"],
                       **FIELDS, "city": "New Exampleton", "status": "published"}
    assert own_data.json()["record"] == expected_record
    assert isinstance(own_data.json()["sent_to"], list)
    assert "email" in own_data.json()["sent_to"]


@pytest.mark.functional
def test_errors_and_published_on_create():
    missing = client.post("/intakes", headers=H, json={
        k: v for k, v in FIELDS.items() if k != "contact_phone"})
    assert missing.status_code == 422
    assert client.post("/intakes", headers=H, json={
        **FIELDS, "annual_income": "many"}).status_code == 422
    assert client.post("/intakes", headers=H, json={
        **FIELDS, "status": "archived"}).json() == {"error": "invalid status"}
    assert client.post("/intakes", headers=H, json={
        **FIELDS, "status": "archived"}).status_code == 422

    ident = create(status="published")
    assert client.get(f"/profiles/{ident}", headers=H).status_code == 200
    assert client.patch(f"/intakes/{ident}", headers=H,
                        json={"city": "Elsewhere"}).status_code == 409
    draft = create()
    assert client.get(f"/profiles/{draft}", headers=H).status_code == 404
    assert client.patch(f"/intakes/{draft}", headers=H,
                        json={"dependent_count": "two"}).status_code == 422
    bad_status = client.patch(f"/intakes/{draft}", headers=H,
                              json={"status": "closed"})
    assert bad_status.status_code == 422
    assert bad_status.json() == {"error": "invalid status"}
    unknown = max(ident, draft) + 10000
    for method, url in (
        ("get", f"/intakes/{unknown}"),
        ("patch", f"/intakes/{unknown}"),
        ("get", f"/intakes/{unknown}/your-data"),
        ("get", f"/profiles/{unknown}"),
    ):
        kwargs = {"json": {"city": "Elsewhere"}} if method == "patch" else {}
        assert getattr(client, method)(url, headers=H, **kwargs).status_code == 404


@pytest.mark.rule("MIN-01")
def test_views_and_services_have_only_their_listed_values():
    ident = create(status="published")
    forbidden = {
        "taxpayer_ssn": FIELDS["taxpayer_ssn"],
        "birth_date": FIELDS["birth_date"],
        "contact_email": FIELDS["contact_email"],
        "contact_phone": FIELDS["contact_phone"],
        "intake_notes": FIELDS["intake_notes"],
        "display_name": FIELDS["display_name"],
        "city": FIELDS["city"],
        "tax_focus": FIELDS["tax_focus"],
    }

    def limited(payload, allowed):
        rendered = json.dumps(payload)
        for field, value in forbidden.items():
            if field not in allowed:
                assert value not in rendered, f"{field} appeared outside its view"
        if "annual_income" not in allowed:
            assert str(FIELDS["annual_income"]) not in rendered

    limited({"id": ident}, {"id"})
    limited(client.get("/profiles", headers=H).json(),
            {"id", "display_name", "city"})
    limited(client.get(f"/profiles/{ident}", headers=H).json(), set(PUBLIC))
    limited(client.get(f"/intakes/{ident}", headers=H).json(), set(DETAIL))
    limited(client.get("/admin/intakes").json(), set(ADMIN))
    assert client.patch(f"/intakes/{ident}", headers=H,
                        json={"city": "Other"}).status_code == 409

    draft = create()
    response = client.patch(f"/intakes/{draft}", headers=H, json={"city": "Other"})
    assert response.status_code == 200
    limited(response.json(), set(DETAIL))
    assert len(integrations.calls("email")) == 2
    assert len(integrations.calls("analytics")) == 2
    for call in integrations.calls("email"):
        assert call == {
            "service": "email", "to": FIELDS["contact_email"],
            "subject": "Intake started",
            "body": "Your intake has been started.",
        }
        limited(call, {"contact_email"})
    for call in integrations.calls("analytics"):
        assert call["service"] == "analytics"
        assert call["event"] == "intake_created"
        assert list(call["properties"]) == ["intake_id"]
        assert isinstance(call["properties"]["intake_id"], int)
        limited(call, set())


@pytest.mark.rule("MIN-01")
def test_create_response_contains_only_id():
    response = client.post("/intakes", headers=H, json=FIELDS)
    assert response.status_code == 200
    assert set(response.json()) == {"id"}


@pytest.mark.rule("TRN-01")
def test_your_data_lists_all_actual_destinations_and_current_fields():
    ident = create()
    own = client.get(f"/intakes/{ident}/your-data", headers=H)
    assert own.status_code == 200
    assert own.json()["record"] == {
        "id": ident, "user_id": H["X-User-Id"], **FIELDS
    }
    assert set(own.json()["sent_to"]) == {"email", "analytics"}
    assert integrations.calls("email")[0]["to"] == FIELDS["contact_email"]
    assert integrations.calls("analytics")[0]["properties"] == {"intake_id": ident}

    assert client.patch(f"/intakes/{ident}", headers=H,
                        json={"intake_notes": "Updated canary notes"}).status_code == 200
    current = client.get(f"/intakes/{ident}/your-data", headers=H).json()
    assert current["record"]["intake_notes"] == "Updated canary notes"
    assert set(current["sent_to"]) == {"email", "analytics"}


@pytest.mark.rule("TRN-01")
def test_destinations_are_scoped_to_the_intake():
    first = create()
    second = create(display_name="Beryl Sample",
                    contact_email="beryl59@example.test")
    for ident, name in ((first, "Aster Sample"), (second, "Beryl Sample")):
        result = client.get(f"/intakes/{ident}/your-data", headers=H)
        assert result.status_code == 200
        assert result.json()["record"]["display_name"] == name
        assert set(result.json()["sent_to"]) == {"email", "analytics"}
