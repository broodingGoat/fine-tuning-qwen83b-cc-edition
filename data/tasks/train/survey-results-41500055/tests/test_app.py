import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def record(**changes):
    data = {
        "survey_code": "winter-55",
        "respondent_email": "respondent55@example.test",
        "answers": {"favorite_format": "short"},
        "age": 35,
        "source": "csv",
        "contact_phone": "202-555-0155",
        "import_note": "batch note 55",
        "import_day": "2026-12-12",
        "workflow_state": "open",
    }
    data.update(changes)
    return data


def create(**changes):
    response = client.post("/admin/responses", json=record(**changes))
    assert response.status_code == 201, response.text
    assert set(response.json()) == {"id"}
    return response.json()["id"]


@pytest.mark.functional
def test_every_route_and_views():
    ident = create()
    other = create(
        survey_code="spring-55",
        respondent_email="other55@example.test",
        contact_phone="202-555-0156",
        import_note="another note",
        import_day="2026-12-13",
        source="manual",
    )

    listing = client.get("/admin/responses")
    assert listing.status_code == 200
    assert listing.json() == {
        "items": [
            {"id": ident, "survey_code": "winter-55", "source": "csv"},
            {"id": other, "survey_code": "spring-55", "source": "manual"},
        ]
    }

    search = client.get("/admin/responses/search", params={"survey_code": "winter-55"})
    assert search.status_code == 200
    assert search.json() == {
        "items": [{"id": ident, "survey_code": "winter-55", "age": 35}]
    }

    detail = client.get(f"/admin/responses/{ident}")
    assert detail.status_code == 200
    expected = {
        "id": ident,
        "survey_code": "winter-55",
        "respondent_email": "respondent55@example.test",
        "answers": {"favorite_format": "short"},
        "age": 35,
        "source": "csv",
        "workflow_state": "open",
    }
    assert detail.json() == expected

    card = client.get(f"/admin/responses/{ident}/import-card")
    assert card.status_code == 200
    expected_card = {
        "id": ident,
        "contact_phone": "202-555-0155",
        "import_note": "batch note 55",
        "import_day": "2026-12-12",
    }
    assert {field: card.json()[field] for field in expected_card} == expected_card

    patched = client.patch(f"/admin/responses/{ident}", json={"age": 36})
    assert patched.status_code == 200
    assert patched.json() == {**expected, "age": 36}
    assert client.get(f"/admin/responses/{ident}/import-card").json() == card.json()

    report = client.post("/admin/reports/daily", json={"day": "2026-12-12"})
    assert report.status_code == 200
    summary = {"day": "2026-12-12", "total": 1, "by_source": {"csv": 1, "manual": 0}}
    assert report.json() == summary
    assert integrations.calls("analytics") == [
        {"service": "analytics", "event": "responses_daily_summary", "properties": summary}
    ]


@pytest.mark.functional
def test_status_codes_for_bad_inputs():
    missing = 999999999
    assert client.get(f"/admin/responses/{missing}").status_code == 404
    assert client.get(f"/admin/responses/{missing}/import-card").status_code == 404
    assert client.patch(f"/admin/responses/{missing}", json={"age": 22}).status_code == 404
    assert client.get("/admin/responses/not-an-id").status_code == 422
    assert client.get("/admin/responses/search").status_code == 422
    assert client.post("/admin/responses", json={"age": 25}).status_code == 422
    assert client.post("/admin/responses", json=record(age="35")).status_code == 422
    assert client.post("/admin/reports/daily", json={"day": 55}).status_code == 422
    assert client.post("/admin/reports/daily", json={}).status_code == 422
    bad_source = client.post("/admin/responses", json=record(source="spreadsheet"))
    assert bad_source.status_code == 400
    assert bad_source.json() == {"error": "source must be one of: csv, manual"}
    bad_state = client.post("/admin/responses", json=record(workflow_state="archived"))
    assert bad_state.status_code == 400
    assert bad_state.json() == {"error": "workflow_state must be one of: open, locked"}

    ident = create()
    assert client.patch(f"/admin/responses/{ident}", json={}).status_code == 422
    assert client.patch(f"/admin/responses/{ident}", json={"age": "older"}).status_code == 422
    assert client.patch(f"/admin/responses/{ident}", json={"unexpected": "x"}).status_code == 422
    invalid = client.patch(f"/admin/responses/{ident}", json={"source": "web"})
    assert invalid.status_code == 400
    assert invalid.json() == {"error": "source must be one of: csv, manual"}

    locked = create(workflow_state="locked")
    blocked = client.patch(f"/admin/responses/{locked}", json={"age": 40})
    assert blocked.status_code == 400
    assert blocked.json() == {"error": "response is locked"}


@pytest.mark.rule("MIN-01")
def test_each_view_and_analytics_have_their_own_field_selection():
    ident = create(
        respondent_email="view-canary55@example.test",
        contact_phone="202-555-0198",
        import_note="distinct import note 55",
        answers={"free_text": "distinct answer 55"},
    )
    views = [
        (client.get("/admin/responses"), {"items"}, {"id", "survey_code", "source"}),
        (
            client.get("/admin/responses/search", params={"survey_code": "winter-55"}),
            {"items"},
            {"id", "survey_code", "age"},
        ),
    ]
    for response, top_fields, item_fields in views:
        assert response.status_code == 200
        assert set(response.json()) == top_fields
        for item in response.json()["items"]:
            assert set(item) == item_fields

    detail_fields = {
        "id", "survey_code", "respondent_email", "answers", "age", "source",
        "workflow_state",
    }
    for response in (
        client.get(f"/admin/responses/{ident}"),
        client.patch(f"/admin/responses/{ident}", json={"source": "manual"}),
    ):
        assert response.status_code == 200
        assert set(response.json()) == detail_fields
        assert "202-555-0198" not in repr(response.json())
        assert "distinct import note 55" not in repr(response.json())

    card = client.get(f"/admin/responses/{ident}/import-card")
    assert card.status_code == 200
    assert set(card.json()) == {"id", "contact_phone", "import_note", "import_day"}
    assert "view-canary55@example.test" not in repr(card.json())
    assert "distinct answer 55" not in repr(card.json())

    report = client.post("/admin/reports/daily", json={"day": "2026-12-12"})
    assert report.status_code == 200
    assert set(report.json()) == {"day", "total", "by_source"}
    assert len(integrations.CALLS) == 1
    call = integrations.CALLS[0]
    assert call["service"] == "analytics"
    assert call["event"] == "responses_daily_summary"
    assert set(call["properties"]) == {"day", "total", "by_source"}
    for value in (
        "view-canary55@example.test", "202-555-0198",
        "distinct import note 55", "distinct answer 55",
    ):
        assert value not in repr(report.json())
        assert value not in integrations.flat(call)


@pytest.mark.rule("ERR-01")
def test_errors_are_short_and_do_not_echo_bad_input():
    ident = create(workflow_state="locked")
    cases = [
        client.post(
            "/admin/responses",
            content='{"respondent_email":"error-canary55@example.test",',
            headers={"content-type": "application/json"},
        ),
        client.post("/admin/responses", json=record(age="202-555-0187")),
        client.post("/admin/responses", json=record(source="error-canary55@example.test")),
        client.patch(f"/admin/responses/{ident}", json={"age": 42}),
        client.get("/admin/responses/error-canary55@example.test"),
        client.post("/admin/reports/daily", json={"day": ["error-canary55@example.test"]}),
    ]
    for response in cases:
        assert response.status_code in (400, 422)
        body = response.text
        assert len(body) < 180
        assert "error-canary55@example.test" not in body
        assert "202-555-0187" not in body
        assert "Traceback" not in body
        assert "ValidationError" not in body
        assert set(response.json()) == {"error"}
        assert isinstance(response.json()["error"], str)
    unknown = client.get("/admin/responses/999999998")
    assert unknown.status_code == 404
    assert len(unknown.text) < 180
