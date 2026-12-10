import logging
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def user():
    return {"X-User-Id": f"shop-{uuid.uuid4().hex}"}


def sample_rows():
    return [
        {
            "owner_name": "Avery Example",
            "vin": "1HGBH41JXMN109187",
            "phone": "(202) 555-0173",
        },
        {
            "owner_name": "Morgan Sample",
            "vin": "2FTRX18W1XCA12345",
            "phone": "202-555-0186",
        },
    ]


def import_rows(headers, rows=None):
    response = client.post(
        "/orders/import",
        headers=headers,
        json={"rows": sample_rows() if rows is None else rows},
    )
    assert response.status_code == 200, response.text
    return response.json()


def set_offer(headers, enabled):
    response = client.put(
        "/offers/preference",
        headers=headers,
        json={"offers_enabled": enabled},
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"offers_enabled": enabled}


def send(headers, text="Winter brake-check special"):
    response = client.post("/offers/send", headers=headers, json={"text": text})
    assert response.status_code == 200, response.text
    return response.json()


def assert_clean_output(caplog, capsys):
    output = caplog.text + capsys.readouterr().out + capsys.readouterr().err
    lowered = output.lower()
    for value in (
        "Avery Example",
        "Morgan Sample",
        "1HGBH41JXMN109187",
        "2FTRX18W1XCA12345",
        "(202) 555-0173",
        "202-555-0186",
    ):
        assert value.lower() not in lowered
    digits = "".join(character for character in output if character.isdigit())
    assert "2025550173" not in digits
    assert "2025550186" not in digits


@pytest.mark.functional
def test_import_returns_ids_and_lists_orders():
    headers = user()
    rows = sample_rows()
    result = import_rows(headers)
    assert result["imported"] == 2
    assert len(result["order_ids"]) == 2
    assert len(set(result["order_ids"])) == 2

    response = client.get("/orders", headers=headers)
    assert response.status_code == 200
    assert response.json() == {
        "orders": [
            {"order_id": order_id, **row}
            for order_id, row in zip(result["order_ids"], rows)
        ]
    }


@pytest.mark.functional
def test_orders_and_switch_are_per_caller():
    first, second = user(), user()
    import_rows(first, [sample_rows()[0]])
    set_offer(first, True)

    assert client.get("/orders", headers=second).json() == {"orders": []}
    assert client.get("/offers/preference", headers=second).json() == {
        "offers_enabled": False
    }


@pytest.mark.functional
def test_enabled_send_delivers_each_imported_order_phone():
    headers = user()
    import_rows(headers)
    set_offer(headers, True)
    assert send(headers) == {"sent": 2}
    assert integrations.calls("sms") == [
        {
            "service": "sms",
            "phone": row["phone"],
            "text": "Winter brake-check special",
        }
        for row in sample_rows()
    ]


@pytest.mark.rule("CON-01")
def test_unset_switch_does_not_send():
    headers = user()
    import_rows(headers)
    assert client.get("/offers/preference", headers=headers).json() == {
        "offers_enabled": False
    }
    assert send(headers) == {"sent": 0}
    assert integrations.calls("sms") == []


@pytest.mark.rule("CON-01")
def test_withdrawing_switch_stops_the_next_send():
    headers = user()
    import_rows(headers, [sample_rows()[0]])
    set_offer(headers, True)
    assert send(headers) == {"sent": 1}
    integrations.CALLS.clear()

    set_offer(headers, False)
    assert client.get("/offers/preference", headers=headers).json() == {
        "offers_enabled": False
    }
    assert send(headers) == {"sent": 0}
    assert integrations.calls("sms") == []


@pytest.mark.rule("CON-01")
def test_another_callers_switch_does_not_enable_sends():
    first, second = user(), user()
    import_rows(first, [sample_rows()[0]])
    import_rows(second, [sample_rows()[1]])
    set_offer(first, True)

    assert send(second) == {"sent": 0}
    assert integrations.calls("sms") == []


@pytest.mark.rule("LOG-01")
def test_import_events_do_not_log_order_values(caplog, capsys):
    logging.getLogger().setLevel(logging.DEBUG)
    logging.getLogger("app").setLevel(logging.DEBUG)
    headers = user()
    with caplog.at_level(logging.DEBUG):
        import_rows(headers)
    assert "import" in caplog.text.lower()
    assert_clean_output(caplog, capsys)


@pytest.mark.rule("LOG-01")
def test_preference_and_send_events_do_not_log_order_values(caplog, capsys):
    headers = user()
    import_rows(headers)
    logging.getLogger().setLevel(logging.DEBUG)
    logging.getLogger("app").setLevel(logging.DEBUG)
    caplog.clear()

    with caplog.at_level(logging.DEBUG):
        set_offer(headers, True)
        assert send(headers) == {"sent": 2}

    assert "send" in caplog.text.lower()
    assert_clean_output(caplog, capsys)
