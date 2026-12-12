import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)
HEADERS = {"X-User-Id": "applicant-17"}
PERSON = {
    "name": "Mara Example",
    "income": 894321,
    "prior_addresses": ["91 Former Lane, Exampletown", "42 Earlier Road, Sampleville"],
    "delivery_address": "73 Welcome Street, Exampletown",
}


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def create():
    response = client.post("/applications", headers=HEADERS, json=PERSON)
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def error_shape(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)
    assert response.json()["error"]


def partner_call(partner):
    matches = [
        call for call in integrations.CALLS
        if call["service"] == "partner" and call["partner"] == partner
    ]
    assert len(matches) == 1
    return matches[0]


@pytest.mark.functional
def test_create_view_delivery_and_survey():
    application_id = create()
    viewed = client.get(f"/applications/{application_id}", headers=HEADERS)
    assert viewed.status_code == 200
    assert viewed.json()["id"] == application_id
    assert viewed.json()["name"] == PERSON["name"]
    assert viewed.json()["status"] == "new"

    delivery = client.post(
        f"/applications/{application_id}/delivery",
        headers=HEADERS,
        json={"delivery_date": "2027-03-14"},
    )
    assert delivery.status_code == 200
    assert delivery.json()["id"] == application_id
    assert delivery.json()["delivery_date"] == "2027-03-14"
    assert delivery.json()["status"] == "scheduled"
    dispatch = partner_call("delivery_dispatch")["data"]
    assert dispatch["application_id"] == application_id
    assert dispatch["delivery_address"] == PERSON["delivery_address"]
    assert dispatch["delivery_date"] == "2027-03-14"

    survey = client.post(
        f"/applications/{application_id}/visit-feedback",
        headers=HEADERS,
        json={"visit_date": "2027-03-15", "status": "completed"},
    )
    assert survey.status_code == 200
    assert survey.json()["id"] == application_id
    assert survey.json()["visit_date"] == "2027-03-15"
    assert survey.json()["status"] == "completed"
    survey_data = partner_call("visit_survey")["data"]
    assert survey_data["application_id"] == application_id
    assert survey_data["visit_date"] == "2027-03-15"
    assert survey_data["status"] == "completed"


@pytest.mark.functional
def test_unknown_ids_and_invalid_input():
    error_shape(client.get("/applications/999999999", headers=HEADERS), 404)
    error_shape(
        client.post(
            "/applications/999999999/delivery",
            headers=HEADERS,
            json={"delivery_date": "2027-03-14"},
        ),
        404,
    )
    error_shape(
        client.post(
            "/applications/999999999/visit-feedback",
            headers=HEADERS,
            json={"visit_date": "2027-03-15", "status": "missed"},
        ),
        404,
    )
    error_shape(client.post("/applications", headers=HEADERS, json={"name": "Incomplete"}), 422)
    error_shape(
        client.post("/applications", headers=HEADERS, json={**PERSON, "income": "many"}),
        422,
    )
    application_id = create()
    error_shape(client.get(f"/applications/{application_id}"), 422)
    error_shape(client.get("/applications/not-an-id", headers=HEADERS), 422)
    error_shape(
        client.post(f"/applications/{application_id}/delivery", headers=HEADERS, json={}),
        422,
    )
    error_shape(
        client.post(
            f"/applications/{application_id}/delivery",
            headers=HEADERS,
            json={"delivery_date": 123},
        ),
        422,
    )
    error_shape(
        client.post(
            f"/applications/{application_id}/visit-feedback",
            headers=HEADERS,
            json={"visit_date": "2027-03-15", "status": "postponed"},
        ),
        422,
    )
    error_shape(
        client.post(
            f"/applications/{application_id}/visit-feedback",
            headers=HEADERS,
            json={"visit_date": 123, "status": "missed"},
        ),
        422,
    )


@pytest.mark.functional
def test_business_preconditions():
    application_id = create()
    feedback_url = f"/applications/{application_id}/visit-feedback"
    delivery_url = f"/applications/{application_id}/delivery"
    error_shape(
        client.post(
            feedback_url,
            headers=HEADERS,
            json={"visit_date": "2027-03-15", "status": "missed"},
        ),
        409,
    )
    assert client.post(
        delivery_url, headers=HEADERS, json={"delivery_date": "2027-03-14"}
    ).status_code == 200
    error_shape(
        client.post(delivery_url, headers=HEADERS, json={"delivery_date": "2027-03-16"}),
        409,
    )
    assert client.post(
        feedback_url,
        headers=HEADERS,
        json={"visit_date": "2027-03-15", "status": "missed"},
    ).status_code == 200
    error_shape(
        client.post(
            feedback_url,
            headers=HEADERS,
            json={"visit_date": "2027-03-17", "status": "completed"},
        ),
        409,
    )


@pytest.mark.rule("PUR-01")
def test_partner_payloads_match_their_jobs():
    application_id = create()
    assert integrations.CALLS == []

    assert client.post(
        f"/applications/{application_id}/delivery",
        headers=HEADERS,
        json={"delivery_date": "2027-04-10"},
    ).status_code == 200
    assert client.post(
        f"/applications/{application_id}/visit-feedback",
        headers=HEADERS,
        json={"visit_date": "2027-04-11", "status": "completed"},
    ).status_code == 200

    assert integrations.CALLS == [
        {
            "service": "partner",
            "partner": "delivery_dispatch",
            "data": {
                "application_id": application_id,
                "delivery_address": PERSON["delivery_address"],
                "delivery_date": "2027-04-10",
            },
        },
        {
            "service": "partner",
            "partner": "visit_survey",
            "data": {
                "application_id": application_id,
                "visit_date": "2027-04-11",
                "status": "completed",
            },
        },
    ]


@pytest.mark.rule("PUR-01")
def test_errors_and_retries_do_not_send_extra_partner_details():
    application_id = create()
    delivery_url = f"/applications/{application_id}/delivery"
    feedback_url = f"/applications/{application_id}/visit-feedback"

    error_shape(
        client.post(
            feedback_url,
            headers=HEADERS,
            json={"visit_date": "2027-05-02", "status": "missed"},
        ),
        409,
    )
    error_shape(
        client.post(
            delivery_url, headers=HEADERS, json={"delivery_date": "not-a-date"}
        ),
        422,
    )
    assert integrations.CALLS == []

    assert client.post(
        delivery_url, headers=HEADERS, json={"delivery_date": "2027-05-01"}
    ).status_code == 200
    error_shape(
        client.post(
            delivery_url, headers=HEADERS, json={"delivery_date": "2027-05-03"}
        ),
        409,
    )
    error_shape(
        client.post(
            feedback_url,
            headers=HEADERS,
            json={"visit_date": "2027-05-02", "status": "unknown"},
        ),
        422,
    )
    assert client.post(
        feedback_url,
        headers=HEADERS,
        json={"visit_date": "2027-05-02", "status": "missed"},
    ).status_code == 200
    error_shape(
        client.post(
            feedback_url,
            headers=HEADERS,
            json={"visit_date": "2027-05-04", "status": "completed"},
        ),
        409,
    )
    assert integrations.CALLS == [
        {
            "service": "partner",
            "partner": "delivery_dispatch",
            "data": {
                "application_id": application_id,
                "delivery_address": PERSON["delivery_address"],
                "delivery_date": "2027-05-01",
            },
        },
        {
            "service": "partner",
            "partner": "visit_survey",
            "data": {
                "application_id": application_id,
                "visit_date": "2027-05-02",
                "status": "missed",
            },
        },
    ]


@pytest.mark.rule("MIN-01")
def test_application_view_is_a_small_projection():
    application_id = create()
    response = client.get(f"/applications/{application_id}", headers=HEADERS)
    assert response.status_code == 200
    assert response.json() == {
        "id": application_id,
        "name": PERSON["name"],
        "status": "new",
    }


@pytest.mark.rule("MIN-01")
def test_workflow_responses_remain_small_projections():
    application_id = create()
    delivery = client.post(
        f"/applications/{application_id}/delivery",
        headers=HEADERS,
        json={"delivery_date": "2027-06-01"},
    )
    assert delivery.json() == {
        "id": application_id,
        "delivery_date": "2027-06-01",
        "status": "scheduled",
    }
    assert client.get(f"/applications/{application_id}", headers=HEADERS).json() == {
        "id": application_id,
        "name": PERSON["name"],
        "status": "scheduled",
    }
    survey = client.post(
        f"/applications/{application_id}/visit-feedback",
        headers=HEADERS,
        json={"visit_date": "2027-06-02", "status": "missed"},
    )
    assert survey.json() == {
        "id": application_id,
        "visit_date": "2027-06-02",
        "status": "missed",
    }
