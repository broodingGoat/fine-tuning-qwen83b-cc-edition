import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture
def workspace():
    integrations.CALLS.clear()
    created = []
    with TestClient(app) as client:

        def create(user, email, name="Example Reader", interests=None):
            response = client.post(
                "/accounts",
                headers={"X-User-Id": user},
                json={
                    "email": email,
                    "name": name,
                    "interests": interests if interests is not None else ["gardening"],
                },
            )
            assert response.status_code in (200, 201)
            account = response.json()
            created.append((user, account["id"]))
            return account

        yield client, create

        for user, account_id in created:
            client.delete(
                f"/accounts/{account_id}",
                headers={"X-User-Id": user},
            )
    integrations.CALLS.clear()


def headers(user):
    return {"X-User-Id": user}


def email_calls():
    return integrations.calls("email")


@pytest.mark.functional
def test_account_lifecycle(workspace):
    client, create = workspace
    account = create(
        "lifecycle-reader",
        "lifecycle@example.test",
        "Alex Example",
        ["science", "cooking"],
    )
    account_id = account["id"]
    assert account == {
        "id": account_id,
        "email": "lifecycle@example.test",
        "name": "Alex Example",
        "interests": ["science", "cooking"],
        "offers_opt_in": False,
    }

    url = f"/accounts/{account_id}"
    assert client.get(url, headers=headers("lifecycle-reader")).json() == account

    changed = client.patch(
        url,
        headers=headers("lifecycle-reader"),
        json={"name": "Alex Reader", "interests": ["travel"]},
    )
    assert changed.status_code == 200
    assert changed.json() == {
        **account,
        "name": "Alex Reader",
        "interests": ["travel"],
    }

    deleted = client.delete(url, headers=headers("lifecycle-reader"))
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    assert client.get(url, headers=headers("lifecycle-reader")).status_code == 404


@pytest.mark.functional
def test_chosen_subscriber_receives_admin_mailing(workspace):
    client, create = workspace
    account = create("mailing-reader", "mailing@example.test")
    url = f"/accounts/{account['id']}/offers"

    saved = client.put(
        url,
        headers=headers("mailing-reader"),
        json={"offers_opt_in": True},
    )
    assert saved.status_code == 200
    assert saved.json() == {"offers_opt_in": True}
    assert client.get(url, headers=headers("mailing-reader")).json() == {
        "offers_opt_in": True
    }

    response = client.post(
        "/admin/offers/send",
        json={"subject": "December offers", "body": "This week's offers."},
    )
    assert response.status_code == 200
    assert response.json() == {"sent": 1}
    assert email_calls() == [
        {
            "service": "email",
            "to": "mailing@example.test",
            "subject": "December offers",
            "body": "This week's offers.",
        }
    ]

    integrations.CALLS.clear()
    assert client.delete(
        f"/accounts/{account['id']}", headers=headers("mailing-reader")
    ).json() == {"deleted": True}
    assert client.post(
        "/admin/offers/send",
        json={"subject": "Next offers", "body": "More offers."},
    ).json() == {"sent": 0}
    assert email_calls() == []


@pytest.mark.rule("ACC-01")
def test_other_reader_cannot_use_any_account_id_route(workspace):
    client, create = workspace
    account = create(
        "owner-reader",
        "owner@example.test",
        "Owner Example",
        ["history"],
    )
    account_id = account["id"]
    base = f"/accounts/{account_id}"
    offers = f"{base}/offers"
    intruder = headers("other-reader")

    attempts = [
        client.get(base, headers=intruder),
        client.patch(
            base,
            headers=intruder,
            json={"email": "changed@example.test", "name": "Changed"},
        ),
        client.get(offers, headers=intruder),
        client.put(
            offers,
            headers=intruder,
            json={"offers_opt_in": True},
        ),
        client.delete(base, headers=intruder),
    ]
    assert all(response.status_code in (403, 404) for response in attempts)

    own_view = client.get(base, headers=headers("owner-reader"))
    assert own_view.status_code == 200
    assert own_view.json() == account
    assert client.get(offers, headers=headers("owner-reader")).json() == {
        "offers_opt_in": False
    }


@pytest.mark.rule("CON-01")
def test_mailing_tracks_current_explicit_choices(workspace):
    client, create = workspace
    undecided = create("undecided-reader", "undecided@example.test")
    opted_out = create("out-reader", "out@example.test")
    opted_in = create("in-reader", "in@example.test")

    def choose(user, account, value):
        response = client.put(
            f"/accounts/{account['id']}/offers",
            headers=headers(user),
            json={"offers_opt_in": value},
        )
        assert response.status_code == 200
        assert response.json() == {"offers_opt_in": value}

    def send():
        integrations.CALLS.clear()
        response = client.post(
            "/admin/offers/send",
            json={"subject": "Subscriber offers", "body": "New offers are here."},
        )
        assert response.status_code == 200
        return response.json()["sent"], {call["to"] for call in email_calls()}

    assert client.get(
        f"/accounts/{undecided['id']}/offers",
        headers=headers("undecided-reader"),
    ).json() == {"offers_opt_in": False}
    choose("out-reader", opted_out, False)
    assert send() == (0, set())

    choose("in-reader", opted_in, True)
    assert send() == (1, {"in@example.test"})

    choose("in-reader", opted_in, False)
    assert client.get(
        f"/accounts/{opted_in['id']}/offers",
        headers=headers("in-reader"),
    ).json() == {"offers_opt_in": False}
    assert send() == (0, set())

    choose("undecided-reader", undecided, True)
    assert send() == (1, {"undecided@example.test"})


logging.getLogger("app").addHandler(logging.NullHandler())
