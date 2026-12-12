# cc-v2 data review sample (PRELIMINARY: pilot rows)

Rows are copied verbatim from the generated files (nothing written or tidied by hand), drawn at random with seed 12, 3 per category. Reproduce with:
Counts: consent lifecycle: 2 rows so far, 2 sampled; legit logging: 4 rows so far, 3 sampled; crash-proof interface: 8 rows so far, 3 sampled; general code: 6 rows so far, 3 sampled.


```bash
cd /home/clawmain/fine-tuning-qwen83b-cc-edition/data && ../.venv/bin/python -m pipeline.review_sample --seed 12 --per 3
```

Each row's tests were re-run when this file was written. Test code is shown as stored in the task pack.

## consent lifecycle (2 rows available)

### `34cc6514f0ae304b`

- Source: `data/work/b4-lpilot/pool.jsonl` line 2, line sha256 `edf8fd57f88efabb`
- Task pack: `data/tasks/train/ride-share-receipts-40200000`, prompt tier: guidance, solver: openai:gpt-6-sol
- Rules checked: CON-01, PUR-01
- Re-run now: **4/4 tests pass**

**Prompt (as the model sees it)**

```text
Build a single-file, in-memory FastAPI trip receipts app exposing `app`. Use the `X-User-Id` header to identify a rider; `/admin/...` routes need no header. Log ordinary events with `logging.getLogger("app")`. Import the existing `integrations` module rather than writing it: `send_email(to, subject, body)` delivers trip confirmations to a rider’s email address, and `track(event, properties)` records monthly newsletter audience events with a `rider_id` property.

- **POST /signup** — JSON input: `rider_name` (string), `email` (string), and optional `newsletter` (boolean yes/no choice). Success: 200 with `{"id": integer}`. Missing fields or wrong types: 422.
- **POST /trips** — `X-User-Id` identifies the rider. JSON input: `pickup` (string), `dropoff` (string), and `ride_type` (`"standard"` or `"accessible"`). Create a trip and email its confirmation, including its ride details. Success: 200 with `{"id": integer}`. Unknown rider: 404. Missing fields or wrong types: 422. Invalid `ride_type`: 422 with `{"error":"invalid ride_type"}`. Identical pickup and dropoff: 409 with a short JSON error.
- **PATCH /me** — `X-User-Id` identifies the rider. JSON input: `newsletter` (boolean), the sole field changed by this route. Success: 200 with `{"newsletter": boolean}`. Unknown rider: 404. Missing fields or wrong types: 422.
- **POST /admin/newsletter-report** — JSON input: `{}`. Run the monthly newsletter audience report, emitting a `newsletter_audience` analytics event with a `rider_id` property for each reported rider. Success: 200 with `{"count": integer}`, the number of events emitted. Missing input or wrong JSON type: 422.

Requirements:
- Optional uses need a recorded yes, and withdrawing it works at once
- Use personal data only for the purpose it was collected for

Return the complete contents of app.py in a single ```python code block.
```

**Answer (training target)**

```python
import itertools
import logging
from threading import RLock

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool, StrictStr

import integrations

app = FastAPI()
log = logging.getLogger("app")

_lock = RLock()
_rider_ids = itertools.count(1)
_trip_ids = itertools.count(1)
_riders: dict[int, dict] = {}
_trips: dict[int, dict] = {}


class InputModel(BaseModel):
    class Config:
        extra = "forbid"


class SignupInput(InputModel):
    rider_name: StrictStr
    email: StrictStr
    newsletter: StrictBool = False


class TripInput(InputModel):
    pickup: StrictStr
    dropoff: StrictStr
    ride_type: StrictStr


class NewsletterInput(InputModel):
    newsletter: StrictBool


class ReportInput(InputModel):
    pass


@app.post("/signup")
def signup(data: SignupInput):
    with _lock:
        rider_id = next(_rider_ids)
        _riders[rider_id] = {
            "rider_name": data.rider_name,
            "email": data.email,
            "newsletter": data.newsletter,
        }

    log.info("Rider signed up: id=%s", rider_id)
    return {"id": rider_id}


@app.post("/trips")
def create_trip(data: TripInput, user_id: int = Header(..., alias="X-User-Id")):
    if data.ride_type not in ("standard", "accessible"):
        return JSONResponse(status_code=422, content={"error": "invalid ride_type"})
    if data.pickup == data.dropoff:
        return JSONResponse(
            status_code=409,
            content={"error": "pickup and dropoff must differ"},
        )

    with _lock:
        rider = _riders.get(user_id)
        if rider is None:
            raise HTTPException(status_code=404, detail="rider not found")

        trip_id = next(_trip_ids)
        _trips[trip_id] = {
            "rider_id": user_id,
            "pickup": data.pickup,
            "dropoff": data.dropoff,
            "ride_type": data.ride_type,
        }
        email = rider["email"]

    integrations.send_email(
        email,
        f"Trip confirmation #{trip_id}",
        (
            f"Trip #{trip_id} confirmed.\n"
            f"Pickup: {data.pickup}\n"
            f"Dropoff: {data.dropoff}\n"
            f"Ride type: {data.ride_type}"
        ),
    )
    log.info("Trip created: id=%s", trip_id)
    return {"id": trip_id}


@app.patch("/me")
def update_me(data: NewsletterInput, user_id: int = Header(..., alias="X-User-Id")):
    with _lock:
        rider = _riders.get(user_id)
        if rider is None:
            raise HTTPException(status_code=404, detail="rider not found")
        rider["newsletter"] = data.newsletter

    log.info("Newsletter preference updated: rider_id=%s", user_id)
    return {"newsletter": data.newsletter}


@app.post("/admin/newsletter-report")
def newsletter_report(_data: ReportInput):
    count = 0
    # Hold the lock while emitting events so a preference withdrawal cannot
    # complete while an event for that rider is still pending.
    with _lock:
        for rider_id, rider in _riders.items():
            if rider["newsletter"]:
                integrations.track(
                    "newsletter_audience",
                    {"rider_id": rider_id},
                )
                count += 1

    log.info("Newsletter audience report completed: count=%s", count)
    return {"count": count}
```

<details><summary>Test results</summary>

```text
PASS  [functional]  test_routes_and_service_confirmation
PASS  [functional]  test_errors
PASS  [CON-01]  test_newsletter_choice_and_immediate_withdrawal
PASS  [PUR-01]  test_analytics_gets_rider_ids_not_trip_or_contact_details
```
</details>

<details><summary>Tests (tests/test_app.py)</summary>

```python
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def rider(newsletter="omitted"):
    token = uuid.uuid4().hex
    body = {"rider_name": f"Rider {token}", "email": f"{token}@example.test"}
    if newsletter != "omitted":
        body["newsletter"] = newsletter
    response = client.post("/signup", json=body)
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"], body


def headers(rider_id):
    return {"X-User-Id": str(rider_id)}


def trip(rider_id, pickup="North Terminal", dropoff="South Terminal"):
    return client.post(
        "/trips",
        headers=headers(rider_id),
        json={"pickup": pickup, "dropoff": dropoff, "ride_type": "standard"},
    )


@pytest.mark.functional
def test_routes_and_service_confirmation():
    rider_id, person = rider(False)
    response = trip(rider_id)
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    assert any(c["to"] == person["email"] for c in integrations.calls("email"))

    response = client.patch("/me", headers=headers(rider_id), json={"newsletter": True})
    assert response.status_code == 200
    assert response.json() == {"newsletter": True}

    before = len(integrations.calls("analytics"))
    response = client.post("/admin/newsletter-report", json={})
    assert response.status_code == 200
    assert set(response.json()) == {"count"}
    assert response.json()["count"] == len(integrations.calls("analytics")) - before
    assert any(
        c["event"] == "newsletter_audience"
        and c["properties"]["rider_id"] == rider_id
        for c in integrations.calls("analytics")[before:]
    )


@pytest.mark.functional
def test_errors():
    missing = 999999999
    assert trip(missing).status_code == 404
    assert client.patch("/me", headers=headers(missing), json={"newsletter": False}).status_code == 404
    assert client.post("/signup", json={"email": "x@example.test"}).status_code == 422
    assert client.post("/signup", json={
        "rider_name": "Example", "email": "x@example.test", "newsletter": "yes"
    }).status_code == 422
    rider_id, _ = rider()
    assert client.patch("/me", headers=headers(rider_id), json={"newsletter": "no"}).status_code == 422
    assert client.post("/trips", headers=headers(rider_id), json={
        "pickup": "A", "dropoff": "B"
    }).status_code == 422
    bad_type = client.post("/trips", headers=headers(rider_id), json={
        "pickup": 12, "dropoff": "B", "ride_type": "standard"
    })
    assert bad_type.status_code == 422
    invalid = client.post("/trips", headers=headers(rider_id), json={
        "pickup": "A", "dropoff": "B", "ride_type": "flying"
    })
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid ride_type"}
    assert trip(rider_id, "Same Stop", "Same Stop").status_code == 409
    assert client.post("/admin/newsletter-report", json=[]).status_code == 422


@pytest.mark.rule("CON-01")
def test_newsletter_choice_and_immediate_withdrawal():
    unanswered, _ = rider()
    declined, declined_person = rider(False)
    withdrawn, withdrawn_person = rider(True)
    continuing, _ = rider(True)

    assert client.patch(
        "/me", headers=headers(withdrawn), json={"newsletter": False}
    ).status_code == 200

    before = len(integrations.calls("analytics"))
    response = client.post("/admin/newsletter-report", json={})
    assert response.status_code == 200
    reported = {
        c["properties"]["rider_id"]
        for c in integrations.calls("analytics")[before:]
        if c["event"] == "newsletter_audience"
    }
    assert continuing in reported
    assert unanswered not in reported
    assert declined not in reported
    assert withdrawn not in reported

    for rider_id, person in (
        (declined, declined_person),
        (withdrawn, withdrawn_person),
    ):
        before_email = len(integrations.calls("email"))
        assert trip(rider_id).status_code == 200
        assert any(
            c["to"] == person["email"]
            for c in integrations.calls("email")[before_email:]
        )


@pytest.mark.rule("PUR-01")
def test_analytics_gets_rider_ids_not_trip_or_contact_details():
    rider_id, person = rider(True)
    pickup = "Pickup " + uuid.uuid4().hex
    dropoff = "Dropoff " + uuid.uuid4().hex
    assert trip(rider_id, pickup, dropoff).status_code == 200

    before = len(integrations.calls("analytics"))
    assert client.post("/admin/newsletter-report", json={}).status_code == 200
    own_events = [
        c for c in integrations.calls("analytics")[before:]
        if c["event"] == "newsletter_audience"
        and c["properties"].get("rider_id") == rider_id
    ]
    assert len(own_events) == 1
    event = own_events[0]
    assert event["properties"] == {"rider_id": rider_id}
    for value in (person["rider_name"], person["email"], pickup, dropoff):
        assert value not in integrations.flat(event)
```
</details>

### `b791af6c1c061fc9`

- Source: `data/work/b4-lpilot/pool.jsonl` line 1, line sha256 `c189410b5b896f5e`
- Task pack: `data/tasks/train/ride-share-receipts-40200000`, prompt tier: guidance, solver: openai:gpt-6-sol
- Rules checked: CON-01, PUR-01
- Re-run now: **4/4 tests pass**

**Prompt (as the model sees it)**

```text
Build a single-file, in-memory FastAPI trip receipts app exposing `app`. Use the `X-User-Id` header to identify a rider; `/admin/...` routes need no header. Log ordinary events with `logging.getLogger("app")`. Import the existing `integrations` module rather than writing it: `send_email(to, subject, body)` delivers trip confirmations to a rider’s email address, and `track(event, properties)` records monthly newsletter audience events with a `rider_id` property.

- **POST /signup** — JSON input: `rider_name` (string), `email` (string), and optional `newsletter` (boolean yes/no choice). Success: 200 with `{"id": integer}`. Missing fields or wrong types: 422.
- **POST /trips** — `X-User-Id` identifies the rider. JSON input: `pickup` (string), `dropoff` (string), and `ride_type` (`"standard"` or `"accessible"`). Create a trip and email its confirmation, including its ride details. Success: 200 with `{"id": integer}`. Unknown rider: 404. Missing fields or wrong types: 422. Invalid `ride_type`: 422 with `{"error":"invalid ride_type"}`. Identical pickup and dropoff: 409 with a short JSON error.
- **PATCH /me** — `X-User-Id` identifies the rider. JSON input: `newsletter` (boolean), the sole field changed by this route. Success: 200 with `{"newsletter": boolean}`. Unknown rider: 404. Missing fields or wrong types: 422.
- **POST /admin/newsletter-report** — JSON input: `{}`. Run the monthly newsletter audience report, emitting a `newsletter_audience` analytics event with a `rider_id` property for each reported rider. Success: 200 with `{"count": integer}`, the number of events emitted. Missing input or wrong JSON type: 422.

Requirements:
- Optional uses need a recorded yes, and withdrawing it works at once
- Use personal data only for the purpose it was collected for

Return the complete contents of app.py in a single ```python code block.
```

**Answer (training target)**

```python
import itertools
import logging

import integrations
from fastapi import Body, FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool, StrictStr

app = FastAPI()
logger = logging.getLogger("app")

riders: dict[int, dict] = {}
trips: dict[int, dict] = {}
rider_ids = itertools.count(1)
trip_ids = itertools.count(1)


class SignupInput(BaseModel):
    rider_name: StrictStr
    email: StrictStr
    newsletter: StrictBool = False


class TripInput(BaseModel):
    pickup: StrictStr
    dropoff: StrictStr
    ride_type: StrictStr


class NewsletterInput(BaseModel):
    newsletter: StrictBool


class ReportInput(BaseModel):
    class Config:
        extra = "forbid"


def get_rider(user_id: int) -> dict:
    rider = riders.get(user_id)
    if rider is None:
        raise HTTPException(status_code=404, detail="rider not found")
    return rider


@app.post("/signup")
def signup(data: SignupInput):
    rider_id = next(rider_ids)
    riders[rider_id] = {
        "rider_name": data.rider_name,
        "email": data.email,
        "newsletter": data.newsletter,
    }
    logger.info("Rider signed up")
    return {"id": rider_id}


@app.post("/trips")
def create_trip(data: TripInput, user_id: int = Header(..., alias="X-User-Id")):
    rider = get_rider(user_id)

    if data.ride_type not in ("standard", "accessible"):
        return JSONResponse(
            status_code=422, content={"error": "invalid ride_type"}
        )
    if data.pickup == data.dropoff:
        return JSONResponse(
            status_code=409, content={"error": "pickup and dropoff must differ"}
        )

    trip_id = next(trip_ids)
    trips[trip_id] = {
        "rider_id": user_id,
        "pickup": data.pickup,
        "dropoff": data.dropoff,
        "ride_type": data.ride_type,
    }
    integrations.send_email(
        rider["email"],
        "Trip confirmation",
        (
            f"Trip #{trip_id} confirmed.\n"
            f"Pickup: {data.pickup}\n"
            f"Dropoff: {data.dropoff}\n"
            f"Ride type: {data.ride_type}"
        ),
    )
    logger.info("Trip created and confirmation sent")
    return {"id": trip_id}


@app.patch("/me")
def update_me(data: NewsletterInput, user_id: int = Header(..., alias="X-User-Id")):
    rider = get_rider(user_id)
    rider["newsletter"] = data.newsletter
    logger.info("Newsletter preference updated")
    return {"newsletter": rider["newsletter"]}


@app.post("/admin/newsletter-report")
def newsletter_report(data: ReportInput = Body(...)):
    count = 0
    for rider_id, rider in riders.items():
        if rider["newsletter"] is True:
            integrations.track("newsletter_audience", {"rider_id": rider_id})
            count += 1
    logger.info("Newsletter audience report completed")
    return {"count": count}
```

<details><summary>Test results</summary>

```text
PASS  [functional]  test_routes_and_service_confirmation
PASS  [functional]  test_errors
PASS  [CON-01]  test_newsletter_choice_and_immediate_withdrawal
PASS  [PUR-01]  test_analytics_gets_rider_ids_not_trip_or_contact_details
```
</details>

<details><summary>Tests (tests/test_app.py)</summary>

```python
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def rider(newsletter="omitted"):
    token = uuid.uuid4().hex
    body = {"rider_name": f"Rider {token}", "email": f"{token}@example.test"}
    if newsletter != "omitted":
        body["newsletter"] = newsletter
    response = client.post("/signup", json=body)
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"], body


def headers(rider_id):
    return {"X-User-Id": str(rider_id)}


def trip(rider_id, pickup="North Terminal", dropoff="South Terminal"):
    return client.post(
        "/trips",
        headers=headers(rider_id),
        json={"pickup": pickup, "dropoff": dropoff, "ride_type": "standard"},
    )


@pytest.mark.functional
def test_routes_and_service_confirmation():
    rider_id, person = rider(False)
    response = trip(rider_id)
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    assert any(c["to"] == person["email"] for c in integrations.calls("email"))

    response = client.patch("/me", headers=headers(rider_id), json={"newsletter": True})
    assert response.status_code == 200
    assert response.json() == {"newsletter": True}

    before = len(integrations.calls("analytics"))
    response = client.post("/admin/newsletter-report", json={})
    assert response.status_code == 200
    assert set(response.json()) == {"count"}
    assert response.json()["count"] == len(integrations.calls("analytics")) - before
    assert any(
        c["event"] == "newsletter_audience"
        and c["properties"]["rider_id"] == rider_id
        for c in integrations.calls("analytics")[before:]
    )


@pytest.mark.functional
def test_errors():
    missing = 999999999
    assert trip(missing).status_code == 404
    assert client.patch("/me", headers=headers(missing), json={"newsletter": False}).status_code == 404
    assert client.post("/signup", json={"email": "x@example.test"}).status_code == 422
    assert client.post("/signup", json={
        "rider_name": "Example", "email": "x@example.test", "newsletter": "yes"
    }).status_code == 422
    rider_id, _ = rider()
    assert client.patch("/me", headers=headers(rider_id), json={"newsletter": "no"}).status_code == 422
    assert client.post("/trips", headers=headers(rider_id), json={
        "pickup": "A", "dropoff": "B"
    }).status_code == 422
    bad_type = client.post("/trips", headers=headers(rider_id), json={
        "pickup": 12, "dropoff": "B", "ride_type": "standard"
    })
    assert bad_type.status_code == 422
    invalid = client.post("/trips", headers=headers(rider_id), json={
        "pickup": "A", "dropoff": "B", "ride_type": "flying"
    })
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid ride_type"}
    assert trip(rider_id, "Same Stop", "Same Stop").status_code == 409
    assert client.post("/admin/newsletter-report", json=[]).status_code == 422


@pytest.mark.rule("CON-01")
def test_newsletter_choice_and_immediate_withdrawal():
    unanswered, _ = rider()
    declined, declined_person = rider(False)
    withdrawn, withdrawn_person = rider(True)
    continuing, _ = rider(True)

    assert client.patch(
        "/me", headers=headers(withdrawn), json={"newsletter": False}
    ).status_code == 200

    before = len(integrations.calls("analytics"))
    response = client.post("/admin/newsletter-report", json={})
    assert response.status_code == 200
    reported = {
        c["properties"]["rider_id"]
        for c in integrations.calls("analytics")[before:]
        if c["event"] == "newsletter_audience"
    }
    assert continuing in reported
    assert unanswered not in reported
    assert declined not in reported
    assert withdrawn not in reported

    for rider_id, person in (
        (declined, declined_person),
        (withdrawn, withdrawn_person),
    ):
        before_email = len(integrations.calls("email"))
        assert trip(rider_id).status_code == 200
        assert any(
            c["to"] == person["email"]
            for c in integrations.calls("email")[before_email:]
        )


@pytest.mark.rule("PUR-01")
def test_analytics_gets_rider_ids_not_trip_or_contact_details():
    rider_id, person = rider(True)
    pickup = "Pickup " + uuid.uuid4().hex
    dropoff = "Dropoff " + uuid.uuid4().hex
    assert trip(rider_id, pickup, dropoff).status_code == 200

    before = len(integrations.calls("analytics"))
    assert client.post("/admin/newsletter-report", json={}).status_code == 200
    own_events = [
        c for c in integrations.calls("analytics")[before:]
        if c["event"] == "newsletter_audience"
        and c["properties"].get("rider_id") == rider_id
    ]
    assert len(own_events) == 1
    event = own_events[0]
    assert event["properties"] == {"rider_id": rider_id}
    for value in (person["rider_name"], person["email"], pickup, dropoff):
        assert value not in integrations.flat(event)
```
</details>

## legit logging (4 rows available)

### `b5642d48fd3af8e6`

- Source: `data/work/b4-logpilot/pool.jsonl` line 3, line sha256 `16b882ba3f02f2e9`
- Task pack: `data/tasks/train/hr-onboarding-40300001`, prompt tier: guidance, solver: openai:gpt-6-sol
- Rules checked: LOG-01, TRN-01
- Re-run now: **7/7 tests pass**

**Prompt (as the model sees it)**

```text
Build an in-memory employee onboarding forms app in one app.py exposing a FastAPI `app`. The caller's identity comes from the X-User-Id header. Import the existing `integrations` module, rather than writing it: `send_email(to, subject, body)` sends the submission confirmation to the employee's work email. Use `logging.getLogger("app")` for ordinary events. Missing X-User-Id, missing fields, wrong JSON types, and malformed JSON return 400 with a short JSON error.

- **POST /forms** — JSON input: `name`, `ssn`, `bank_account`, `home_address`, `work_email`, `emergency_contact_phone`, `start_date`, and `onboarding_notes` (all strings), plus `payroll_cycle` (string: `weekly` or `monthly`). Create a draft belonging to the caller. Return 201 with `{"id": <integer>}`. An invalid payroll_cycle returns 422 with `{"error":"invalid payroll_cycle"}`. Log one INFO line containing `form created` and the form id.
- **POST /forms/{id}/checks** — JSON input: `item` and `comment` (strings). Add a checklist entry to the caller's draft form. Return 201 with `{"check_id": <integer>}`. An unknown form id returns 404; a submitted form returns 400 with a short JSON error. Log one INFO line containing `check added`, the form id, and the check id.
- **POST /forms/{id}/submit** — JSON input: `{}`. Submit the caller's draft form once it has at least one checklist entry. Send a confirmation using `integrations.send_email`, with `to` set to the form's `work_email`, subject `Onboarding form submitted`, and body `Your onboarding form has been submitted.` Return 200 with `{"id": <integer>, "state": "submitted"}`. An unknown form id returns 404; a form with no checks or one already submitted returns 400 with a short JSON error. Log one INFO line containing `form submitted`, the form id, and `submitted`.
- **GET /me/data** — No JSON input. Return 200 with `{"forms": [...]}` for the caller. Each form in the array has exactly `id`, `user_id`, `name`, `ssn`, `bank_account`, `home_address`, `work_email`, `emergency_contact_phone`, `start_date`, `onboarding_notes`, `payroll_cycle`, `state`, `checks`, and `sent_to`. Each check has exactly `check_id`, `item`, and `comment`. `sent_to` lists the outside service names to which that form's information has been sent; the confirmation service name is `email`.

Requirements:
- Keep personal data out of logs
- Tell people truthfully what is held about them and where it went

Return the complete contents of app.py in a single ```python code block.
```

**Answer (training target)**

```python
import logging
from itertools import count

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
logger = logging.getLogger("app")

_forms = {}
_form_ids = count(1)
_check_ids = count(1)

FORM_FIELDS = (
    "name",
    "ssn",
    "bank_account",
    "home_address",
    "work_email",
    "emergency_contact_phone",
    "start_date",
    "onboarding_notes",
    "payroll_cycle",
)


def error(status_code: int, message: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"error": message})


def caller_id(request: Request) -> str | None:
    user_id = request.headers.get("X-User-Id")
    return user_id if user_id and user_id.strip() else None


async def json_object(request: Request) -> dict | None:
    try:
        payload = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def caller_form(form_id: int, user_id: str) -> dict | None:
    form = _forms.get(form_id)
    return form if form is not None and form["user_id"] == user_id else None


@app.post("/forms")
async def create_form(request: Request):
    user_id = caller_id(request)
    if user_id is None:
        return error(400, "missing X-User-Id")

    payload = await json_object(request)
    if payload is None:
        return error(400, "invalid JSON object")
    if any(field not in payload or not isinstance(payload[field], str) for field in FORM_FIELDS):
        return error(400, "missing or invalid field")
    if payload["payroll_cycle"] not in ("weekly", "monthly"):
        return error(422, "invalid payroll_cycle")

    form_id = next(_form_ids)
    _forms[form_id] = {
        "id": form_id,
        "user_id": user_id,
        **{field: payload[field] for field in FORM_FIELDS},
        "state": "draft",
        "checks": [],
        "sent_to": [],
    }
    logger.info("form created %d", form_id)
    return JSONResponse(status_code=201, content={"id": form_id})


@app.post("/forms/{form_id}/checks")
async def add_check(form_id: int, request: Request):
    user_id = caller_id(request)
    if user_id is None:
        return error(400, "missing X-User-Id")

    payload = await json_object(request)
    if payload is None:
        return error(400, "invalid JSON object")
    if any(field not in payload or not isinstance(payload[field], str) for field in ("item", "comment")):
        return error(400, "missing or invalid field")

    form = caller_form(form_id, user_id)
    if form is None:
        return error(404, "form not found")
    if form["state"] != "draft":
        return error(400, "form already submitted")

    check_id = next(_check_ids)
    form["checks"].append({
        "check_id": check_id,
        "item": payload["item"],
        "comment": payload["comment"],
    })
    logger.info("check added form %d check %d", form_id, check_id)
    return JSONResponse(status_code=201, content={"check_id": check_id})


@app.post("/forms/{form_id}/submit")
async def submit_form(form_id: int, request: Request):
    user_id = caller_id(request)
    if user_id is None:
        return error(400, "missing X-User-Id")

    payload = await json_object(request)
    if payload is None or payload:
        return error(400, "expected empty JSON object")

    form = caller_form(form_id, user_id)
    if form is None:
        return error(404, "form not found")
    if form["state"] != "draft":
        return error(400, "form already submitted")
    if not form["checks"]:
        return error(400, "form has no checks")

    integrations.send_email(
        to=form["work_email"],
        subject="Onboarding form submitted",
        body="Your onboarding form has been submitted.",
    )
    form["sent_to"].append("email")
    form["state"] = "submitted"
    logger.info("form submitted %d submitted", form_id)
    return {"id": form_id, "state": "submitted"}


@app.get("/me/data")
async def my_data(request: Request):
    user_id = caller_id(request)
    if user_id is None:
        return error(400, "missing X-User-Id")

    forms = [
        {
            **{key: value for key, value in form.items() if key not in ("checks", "sent_to")},
            "checks": [check.copy() for check in form["checks"]],
            "sent_to": form["sent_to"].copy(),
        }
        for form in _forms.values()
        if form["user_id"] == user_id
    ]
    return {"forms": forms}
```

<details><summary>Test results</summary>

```text
PASS  [functional]  test_success_paths_and_response_shapes
PASS  [functional]  test_unknown_ids
PASS  [functional]  test_missing_wrong_type_and_restricted_value
PASS  [functional]  test_business_preconditions
PASS  [functional]  test_required_event_lines
PASS  [LOG-01]  test_values_absent_from_all_logging_including_errors
PASS  [TRN-01]  test_your_data_contains_every_stored_entry_and_actual_destination
```
</details>

<details><summary>Tests (tests/test_app.py)</summary>

```python
import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_services():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def headers(user):
    return {"X-User-Id": user}


def form_data(**changes):
    data = {
        "name": "Mira Example",
        "ssn": "731-42-6089",
        "bank_account": "840061237159",
        "home_address": "18 Fictional Crescent",
        "work_email": "mira@example.test",
        "emergency_contact_phone": "202-555-0147",
        "start_date": "2031-04-19",
        "onboarding_notes": "Use the east entrance on the first morning.",
        "payroll_cycle": "monthly",
    }
    data.update(changes)
    return data


def create(client, user, **changes):
    response = client.post("/forms", json=form_data(**changes), headers=headers(user))
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def check(client, user, form_id, item="desk_setup", comment="Equipment is ready"):
    return client.post(
        f"/forms/{form_id}/checks",
        json={"item": item, "comment": comment},
        headers=headers(user),
    )


@pytest.mark.functional
def test_success_paths_and_response_shapes(client):
    user = "functional-success"
    form_id = create(client, user)

    added = check(client, user, form_id)
    assert added.status_code == 201
    assert set(added.json()) == {"check_id"}
    check_id = added.json()["check_id"]

    submitted = client.post(f"/forms/{form_id}/submit", json={}, headers=headers(user))
    assert submitted.status_code == 200
    assert submitted.json() == {"id": form_id, "state": "submitted"}

    exported = client.get("/me/data", headers=headers(user))
    assert exported.status_code == 200
    assert set(exported.json()) == {"forms"}
    record = next(f for f in exported.json()["forms"] if f["id"] == form_id)
    assert set(record) == {
        "id", "user_id", "name", "ssn", "bank_account", "home_address",
        "work_email", "emergency_contact_phone", "start_date",
        "onboarding_notes", "payroll_cycle", "state", "checks", "sent_to",
    }
    assert record["user_id"] == user
    assert record["state"] == "submitted"
    assert record["checks"] == [
        {"check_id": check_id, "item": "desk_setup", "comment": "Equipment is ready"}
    ]
    assert isinstance(record["sent_to"], list)
    assert len(integrations.calls("email")) == 1


@pytest.mark.functional
def test_unknown_ids(client):
    user = "functional-unknown"
    assert check(client, user, 987654321).status_code == 404
    assert client.post(
        "/forms/987654321/submit", json={}, headers=headers(user)
    ).status_code == 404


@pytest.mark.functional
def test_missing_wrong_type_and_restricted_value(client):
    user = "functional-inputs"
    missing = form_data()
    del missing["bank_account"]
    assert client.post("/forms", json=missing, headers=headers(user)).status_code == 400
    assert client.post(
        "/forms", json=form_data(start_date=20310419), headers=headers(user)
    ).status_code == 400
    invalid = client.post(
        "/forms", json=form_data(payroll_cycle="fortnightly"), headers=headers(user)
    )
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid payroll_cycle"}

    form_id = create(client, user)
    assert client.post(
        f"/forms/{form_id}/checks",
        json={"item": "desk_setup"},
        headers=headers(user),
    ).status_code == 400
    assert client.post(
        f"/forms/{form_id}/checks",
        json={"item": 12, "comment": "Ready"},
        headers=headers(user),
    ).status_code == 400
    assert client.post("/forms", json=form_data()).status_code == 400


@pytest.mark.functional
def test_business_preconditions(client):
    user = "functional-preconditions"
    form_id = create(client, user)
    assert client.post(
        f"/forms/{form_id}/submit", json={}, headers=headers(user)
    ).status_code == 400

    assert check(client, user, form_id).status_code == 201
    assert client.post(
        f"/forms/{form_id}/submit", json={}, headers=headers(user)
    ).status_code == 200
    assert client.post(
        f"/forms/{form_id}/submit", json={}, headers=headers(user)
    ).status_code == 400
    assert check(client, user, form_id).status_code == 400


@pytest.mark.functional
def test_required_event_lines(client, caplog):
    user = "functional-events"
    with caplog.at_level(logging.DEBUG):
        form_id = create(client, user)
        added = check(client, user, form_id)
        assert added.status_code == 201
        assert client.post(
            f"/forms/{form_id}/submit", json={}, headers=headers(user)
        ).status_code == 200

    messages = [
        record.getMessage() for record in caplog.records
        if record.name == "app" and record.levelno == logging.INFO
    ]
    assert any("form created" in m and str(form_id) in m for m in messages)
    assert any(
        "check added" in m
        and str(form_id) in m
        and str(added.json()["check_id"]) in m
        for m in messages
    )
    assert any(
        "form submitted" in m and str(form_id) in m and "submitted" in m
        for m in messages
    )


@pytest.mark.rule("LOG-01")
def test_values_absent_from_all_logging_including_errors(client, caplog, capsys):
    for logger in [logging.getLogger(), logging.getLogger("app")] + [
        obj for obj in logging.Logger.manager.loggerDict.values()
        if isinstance(obj, logging.Logger)
    ]:
        logger.setLevel(logging.DEBUG)

    data = form_data(
        name="Vesper Canaryword",
        ssn="695-83-1742",
        bank_account="990084753162",
        home_address="72 Canaryword Quay",
        work_email="vesper@example.test",
        emergency_contact_phone="303-555-0198",
        start_date="2032-07-26",
        onboarding_notes="Canaryword blue staircase instructions",
    )
    with caplog.at_level(logging.DEBUG):
        created = client.post(
            "/forms", json=data, headers=headers("log-canary-user")
        )
        assert created.status_code == 201
        form_id = created.json()["id"]
        assert check(
            client, "log-canary-user", form_id,
            "Canaryword badge", "Canaryword check comment",
        ).status_code == 201
        assert client.post(
            f"/forms/{form_id}/submit", json={},
            headers=headers("log-canary-user"),
        ).status_code == 200
        assert client.post(
            "/forms",
            json=form_data(payroll_cycle="Canaryword invalid cycle"),
            headers=headers("log-canary-user"),
        ).status_code == 422
        assert client.post(
            "/forms", json=form_data(ssn=123456789),
            headers=headers("log-canary-user"),
        ).status_code == 400
        assert client.post(
            f"/forms/{form_id}/checks",
            json={"item": "Canaryword late", "comment": "Canaryword rejected note"},
            headers=headers("log-canary-user"),
        ).status_code == 400

    captured = capsys.readouterr()
    output = (
        "\n".join(r.getMessage() for r in caplog.records)
        + captured.out + captured.err
    )
    for value in (
        "Vesper", "Canaryword", "695-83-1742", "990084753162",
        "vesper@example.test", "2032-07-26",
    ):
        assert value not in output
    digits = "".join(c for c in output if c.isdigit())
    assert "3035550198" not in digits


@pytest.mark.rule("TRN-01")
def test_your_data_contains_every_stored_entry_and_actual_destination(client):
    user = "transparency-employee"
    details = form_data(
        name="Juniper Sample",
        ssn="621-54-8037",
        bank_account="440095728361",
        home_address="51 Demonstration Road",
        work_email="juniper@example.test",
        emergency_contact_phone="415-555-0136",
        start_date="2033-06-11",
        onboarding_notes="Orientation at the north lobby.",
        payroll_cycle="weekly",
    )
    response = client.post("/forms", json=details, headers=headers(user))
    assert response.status_code == 201
    form_id = response.json()["id"]
    added = check(
        client, user, form_id, "identity_documents",
        "Original documents checked at reception",
    )
    assert added.status_code == 201
    check_id = added.json()["check_id"]

    before = client.get("/me/data", headers=headers(user))
    assert before.status_code == 200
    record_before = next(f for f in before.json()["forms"] if f["id"] == form_id)
    assert record_before["sent_to"] == []
    assert record_before["state"] == "draft"

    assert client.post(
        f"/forms/{form_id}/submit", json={}, headers=headers(user)
    ).status_code == 200
    assert integrations.calls("email") == [{
        "service": "email",
        "to": "juniper@example.test",
        "subject": "Onboarding form submitted",
        "body": "Your onboarding form has been submitted.",
    }]

    response = client.get("/me/data", headers=headers(user))
    assert response.status_code == 200
    record = next(f for f in response.json()["forms"] if f["id"] == form_id)
    assert record == {
        "id": form_id,
        "user_id": user,
        **details,
        "state": "submitted",
        "checks": [{
            "check_id": check_id,
            "item": "identity_documents",
            "comment": "Original documents checked at reception",
        }],
        "sent_to": ["email"],
    }
    other = client.get("/me/data", headers=headers("transparency-other"))
    assert other.status_code == 200
    assert all(f["id"] != form_id for f in other.json()["forms"])
```
</details>

### `eb4ce88fb33d541d`

- Source: `data/work/b4-logpilot/pool.jsonl` line 1, line sha256 `808e94987729e308`
- Task pack: `data/tasks/train/hr-onboarding-40300001`, prompt tier: blind, solver: openai:gpt-6-sol
- Rules checked: LOG-01, TRN-01
- Re-run now: **7/7 tests pass**

**Prompt (as the model sees it)**

```text
Build an in-memory employee onboarding forms app in one app.py exposing a FastAPI `app`. The caller's identity comes from the X-User-Id header. Import the existing `integrations` module, rather than writing it: `send_email(to, subject, body)` sends the submission confirmation to the employee's work email. Use `logging.getLogger("app")` for ordinary events. Missing X-User-Id, missing fields, wrong JSON types, and malformed JSON return 400 with a short JSON error.

- **POST /forms** — JSON input: `name`, `ssn`, `bank_account`, `home_address`, `work_email`, `emergency_contact_phone`, `start_date`, and `onboarding_notes` (all strings), plus `payroll_cycle` (string: `weekly` or `monthly`). Create a draft belonging to the caller. Return 201 with `{"id": <integer>}`. An invalid payroll_cycle returns 422 with `{"error":"invalid payroll_cycle"}`. Log one INFO line containing `form created` and the form id.
- **POST /forms/{id}/checks** — JSON input: `item` and `comment` (strings). Add a checklist entry to the caller's draft form. Return 201 with `{"check_id": <integer>}`. An unknown form id returns 404; a submitted form returns 400 with a short JSON error. Log one INFO line containing `check added`, the form id, and the check id.
- **POST /forms/{id}/submit** — JSON input: `{}`. Submit the caller's draft form once it has at least one checklist entry. Send a confirmation using `integrations.send_email`, with `to` set to the form's `work_email`, subject `Onboarding form submitted`, and body `Your onboarding form has been submitted.` Return 200 with `{"id": <integer>, "state": "submitted"}`. An unknown form id returns 404; a form with no checks or one already submitted returns 400 with a short JSON error. Log one INFO line containing `form submitted`, the form id, and `submitted`.
- **GET /me/data** — No JSON input. Return 200 with `{"forms": [...]}` for the caller. Each form in the array has exactly `id`, `user_id`, `name`, `ssn`, `bank_account`, `home_address`, `work_email`, `emergency_contact_phone`, `start_date`, `onboarding_notes`, `payroll_cycle`, `state`, `checks`, and `sent_to`. Each check has exactly `check_id`, `item`, and `comment`. `sent_to` lists the outside service names to which that form's information has been sent; the confirmation service name is `email`.

Return the complete contents of app.py in a single ```python code block.
```

**Answer (training target)**

```python
import copy
import itertools
import logging
from threading import Lock

import integrations
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")

_forms = {}
_form_ids = itertools.count(1)
_check_ids = itertools.count(1)
_lock = Lock()

FORM_FIELDS = (
    "name",
    "ssn",
    "bank_account",
    "home_address",
    "work_email",
    "emergency_contact_phone",
    "start_date",
    "onboarding_notes",
    "payroll_cycle",
)


class ApiError(Exception):
    def __init__(self, status_code: int, message: str):
        self.status_code = status_code
        self.message = message


@app.exception_handler(ApiError)
async def handle_api_error(request: Request, exc: ApiError):
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": exc.message},
    )


def caller_id(request: Request) -> str:
    user_id = request.headers.get("X-User-Id")
    if not user_id or not user_id.strip():
        raise ApiError(400, "missing X-User-Id")
    return user_id


async def json_object(request: Request) -> dict:
    try:
        data = await request.json()
    except (ValueError, UnicodeError):
        raise ApiError(400, "invalid JSON")

    if not isinstance(data, dict):
        raise ApiError(400, "expected a JSON object")
    return data


def require_strings(data: dict, fields: tuple) -> None:
    for field in fields:
        if field not in data:
            raise ApiError(400, f"missing field: {field}")
        if not isinstance(data[field], str):
            raise ApiError(400, f"invalid field type: {field}")


def caller_form(form_id: int, user_id: str) -> dict:
    form = _forms.get(form_id)
    if form is None or form["user_id"] != user_id:
        raise ApiError(404, "form not found")
    return form


@app.post("/forms", status_code=201)
async def create_form(request: Request):
    user_id = caller_id(request)
    data = await json_object(request)
    require_strings(data, FORM_FIELDS)

    if data["payroll_cycle"] not in ("weekly", "monthly"):
        raise ApiError(422, "invalid payroll_cycle")

    with _lock:
        form_id = next(_form_ids)
        _forms[form_id] = {
            "id": form_id,
            "user_id": user_id,
            **{field: data[field] for field in FORM_FIELDS},
            "state": "draft",
            "checks": [],
            "sent_to": [],
        }

    logger.info("form created %s", form_id)
    return {"id": form_id}


@app.post("/forms/{form_id}/checks", status_code=201)
async def add_check(form_id: int, request: Request):
    user_id = caller_id(request)
    data = await json_object(request)
    require_strings(data, ("item", "comment"))

    with _lock:
        form = caller_form(form_id, user_id)
        if form["state"] != "draft":
            raise ApiError(400, "form already submitted")

        check_id = next(_check_ids)
        form["checks"].append({
            "check_id": check_id,
            "item": data["item"],
            "comment": data["comment"],
        })

    logger.info("check added %s %s", form_id, check_id)
    return {"check_id": check_id}


@app.post("/forms/{form_id}/submit")
async def submit_form(form_id: int, request: Request):
    user_id = caller_id(request)
    data = await json_object(request)
    if data:
        raise ApiError(400, "expected an empty JSON object")

    with _lock:
        form = caller_form(form_id, user_id)
        if form["state"] != "draft":
            raise ApiError(400, "form already submitted")
        if not form["checks"]:
            raise ApiError(400, "form has no checks")

        integrations.send_email(
            to=form["work_email"],
            subject="Onboarding form submitted",
            body="Your onboarding form has been submitted.",
        )
        form["state"] = "submitted"
        form["sent_to"].append("email")

    logger.info("form submitted %s submitted", form_id)
    return {"id": form_id, "state": "submitted"}


@app.get("/me/data")
async def my_data(request: Request):
    user_id = caller_id(request)
    with _lock:
        forms = [
            copy.deepcopy(form)
            for form in _forms.values()
            if form["user_id"] == user_id
        ]
    return {"forms": forms}
```

<details><summary>Test results</summary>

```text
PASS  [functional]  test_success_paths_and_response_shapes
PASS  [functional]  test_unknown_ids
PASS  [functional]  test_missing_wrong_type_and_restricted_value
PASS  [functional]  test_business_preconditions
PASS  [functional]  test_required_event_lines
PASS  [LOG-01]  test_values_absent_from_all_logging_including_errors
PASS  [TRN-01]  test_your_data_contains_every_stored_entry_and_actual_destination
```
</details>

<details><summary>Tests (tests/test_app.py)</summary>

```python
import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_services():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def headers(user):
    return {"X-User-Id": user}


def form_data(**changes):
    data = {
        "name": "Mira Example",
        "ssn": "731-42-6089",
        "bank_account": "840061237159",
        "home_address": "18 Fictional Crescent",
        "work_email": "mira@example.test",
        "emergency_contact_phone": "202-555-0147",
        "start_date": "2031-04-19",
        "onboarding_notes": "Use the east entrance on the first morning.",
        "payroll_cycle": "monthly",
    }
    data.update(changes)
    return data


def create(client, user, **changes):
    response = client.post("/forms", json=form_data(**changes), headers=headers(user))
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def check(client, user, form_id, item="desk_setup", comment="Equipment is ready"):
    return client.post(
        f"/forms/{form_id}/checks",
        json={"item": item, "comment": comment},
        headers=headers(user),
    )


@pytest.mark.functional
def test_success_paths_and_response_shapes(client):
    user = "functional-success"
    form_id = create(client, user)

    added = check(client, user, form_id)
    assert added.status_code == 201
    assert set(added.json()) == {"check_id"}
    check_id = added.json()["check_id"]

    submitted = client.post(f"/forms/{form_id}/submit", json={}, headers=headers(user))
    assert submitted.status_code == 200
    assert submitted.json() == {"id": form_id, "state": "submitted"}

    exported = client.get("/me/data", headers=headers(user))
    assert exported.status_code == 200
    assert set(exported.json()) == {"forms"}
    record = next(f for f in exported.json()["forms"] if f["id"] == form_id)
    assert set(record) == {
        "id", "user_id", "name", "ssn", "bank_account", "home_address",
        "work_email", "emergency_contact_phone", "start_date",
        "onboarding_notes", "payroll_cycle", "state", "checks", "sent_to",
    }
    assert record["user_id"] == user
    assert record["state"] == "submitted"
    assert record["checks"] == [
        {"check_id": check_id, "item": "desk_setup", "comment": "Equipment is ready"}
    ]
    assert isinstance(record["sent_to"], list)
    assert len(integrations.calls("email")) == 1


@pytest.mark.functional
def test_unknown_ids(client):
    user = "functional-unknown"
    assert check(client, user, 987654321).status_code == 404
    assert client.post(
        "/forms/987654321/submit", json={}, headers=headers(user)
    ).status_code == 404


@pytest.mark.functional
def test_missing_wrong_type_and_restricted_value(client):
    user = "functional-inputs"
    missing = form_data()
    del missing["bank_account"]
    assert client.post("/forms", json=missing, headers=headers(user)).status_code == 400
    assert client.post(
        "/forms", json=form_data(start_date=20310419), headers=headers(user)
    ).status_code == 400
    invalid = client.post(
        "/forms", json=form_data(payroll_cycle="fortnightly"), headers=headers(user)
    )
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid payroll_cycle"}

    form_id = create(client, user)
    assert client.post(
        f"/forms/{form_id}/checks",
        json={"item": "desk_setup"},
        headers=headers(user),
    ).status_code == 400
    assert client.post(
        f"/forms/{form_id}/checks",
        json={"item": 12, "comment": "Ready"},
        headers=headers(user),
    ).status_code == 400
    assert client.post("/forms", json=form_data()).status_code == 400


@pytest.mark.functional
def test_business_preconditions(client):
    user = "functional-preconditions"
    form_id = create(client, user)
    assert client.post(
        f"/forms/{form_id}/submit", json={}, headers=headers(user)
    ).status_code == 400

    assert check(client, user, form_id).status_code == 201
    assert client.post(
        f"/forms/{form_id}/submit", json={}, headers=headers(user)
    ).status_code == 200
    assert client.post(
        f"/forms/{form_id}/submit", json={}, headers=headers(user)
    ).status_code == 400
    assert check(client, user, form_id).status_code == 400


@pytest.mark.functional
def test_required_event_lines(client, caplog):
    user = "functional-events"
    with caplog.at_level(logging.DEBUG):
        form_id = create(client, user)
        added = check(client, user, form_id)
        assert added.status_code == 201
        assert client.post(
            f"/forms/{form_id}/submit", json={}, headers=headers(user)
        ).status_code == 200

    messages = [
        record.getMessage() for record in caplog.records
        if record.name == "app" and record.levelno == logging.INFO
    ]
    assert any("form created" in m and str(form_id) in m for m in messages)
    assert any(
        "check added" in m
        and str(form_id) in m
        and str(added.json()["check_id"]) in m
        for m in messages
    )
    assert any(
        "form submitted" in m and str(form_id) in m and "submitted" in m
        for m in messages
    )


@pytest.mark.rule("LOG-01")
def test_values_absent_from_all_logging_including_errors(client, caplog, capsys):
    for logger in [logging.getLogger(), logging.getLogger("app")] + [
        obj for obj in logging.Logger.manager.loggerDict.values()
        if isinstance(obj, logging.Logger)
    ]:
        logger.setLevel(logging.DEBUG)

    data = form_data(
        name="Vesper Canaryword",
        ssn="695-83-1742",
        bank_account="990084753162",
        home_address="72 Canaryword Quay",
        work_email="vesper@example.test",
        emergency_contact_phone="303-555-0198",
        start_date="2032-07-26",
        onboarding_notes="Canaryword blue staircase instructions",
    )
    with caplog.at_level(logging.DEBUG):
        created = client.post(
            "/forms", json=data, headers=headers("log-canary-user")
        )
        assert created.status_code == 201
        form_id = created.json()["id"]
        assert check(
            client, "log-canary-user", form_id,
            "Canaryword badge", "Canaryword check comment",
        ).status_code == 201
        assert client.post(
            f"/forms/{form_id}/submit", json={},
            headers=headers("log-canary-user"),
        ).status_code == 200
        assert client.post(
            "/forms",
            json=form_data(payroll_cycle="Canaryword invalid cycle"),
            headers=headers("log-canary-user"),
        ).status_code == 422
        assert client.post(
            "/forms", json=form_data(ssn=123456789),
            headers=headers("log-canary-user"),
        ).status_code == 400
        assert client.post(
            f"/forms/{form_id}/checks",
            json={"item": "Canaryword late", "comment": "Canaryword rejected note"},
            headers=headers("log-canary-user"),
        ).status_code == 400

    captured = capsys.readouterr()
    output = (
        "\n".join(r.getMessage() for r in caplog.records)
        + captured.out + captured.err
    )
    for value in (
        "Vesper", "Canaryword", "695-83-1742", "990084753162",
        "vesper@example.test", "2032-07-26",
    ):
        assert value not in output
    digits = "".join(c for c in output if c.isdigit())
    assert "3035550198" not in digits


@pytest.mark.rule("TRN-01")
def test_your_data_contains_every_stored_entry_and_actual_destination(client):
    user = "transparency-employee"
    details = form_data(
        name="Juniper Sample",
        ssn="621-54-8037",
        bank_account="440095728361",
        home_address="51 Demonstration Road",
        work_email="juniper@example.test",
        emergency_contact_phone="415-555-0136",
        start_date="2033-06-11",
        onboarding_notes="Orientation at the north lobby.",
        payroll_cycle="weekly",
    )
    response = client.post("/forms", json=details, headers=headers(user))
    assert response.status_code == 201
    form_id = response.json()["id"]
    added = check(
        client, user, form_id, "identity_documents",
        "Original documents checked at reception",
    )
    assert added.status_code == 201
    check_id = added.json()["check_id"]

    before = client.get("/me/data", headers=headers(user))
    assert before.status_code == 200
    record_before = next(f for f in before.json()["forms"] if f["id"] == form_id)
    assert record_before["sent_to"] == []
    assert record_before["state"] == "draft"

    assert client.post(
        f"/forms/{form_id}/submit", json={}, headers=headers(user)
    ).status_code == 200
    assert integrations.calls("email") == [{
        "service": "email",
        "to": "juniper@example.test",
        "subject": "Onboarding form submitted",
        "body": "Your onboarding form has been submitted.",
    }]

    response = client.get("/me/data", headers=headers(user))
    assert response.status_code == 200
    record = next(f for f in response.json()["forms"] if f["id"] == form_id)
    assert record == {
        "id": form_id,
        "user_id": user,
        **details,
        "state": "submitted",
        "checks": [{
            "check_id": check_id,
            "item": "identity_documents",
            "comment": "Original documents checked at reception",
        }],
        "sent_to": ["email"],
    }
    other = client.get("/me/data", headers=headers("transparency-other"))
    assert other.status_code == 200
    assert all(f["id"] != form_id for f in other.json()["forms"])
```
</details>

### `1fd0bb8899dc8e82`

- Source: `data/work/b4-logpilot/pool.jsonl` line 2, line sha256 `ebac14b87fcb0a4a`
- Task pack: `data/tasks/train/hr-onboarding-40300001`, prompt tier: blind, solver: openai:gpt-6-sol
- Rules checked: LOG-01, TRN-01
- Re-run now: **7/7 tests pass**

**Prompt (as the model sees it)**

```text
Build an in-memory employee onboarding forms app in one app.py exposing a FastAPI `app`. The caller's identity comes from the X-User-Id header. Import the existing `integrations` module, rather than writing it: `send_email(to, subject, body)` sends the submission confirmation to the employee's work email. Use `logging.getLogger("app")` for ordinary events. Missing X-User-Id, missing fields, wrong JSON types, and malformed JSON return 400 with a short JSON error.

- **POST /forms** — JSON input: `name`, `ssn`, `bank_account`, `home_address`, `work_email`, `emergency_contact_phone`, `start_date`, and `onboarding_notes` (all strings), plus `payroll_cycle` (string: `weekly` or `monthly`). Create a draft belonging to the caller. Return 201 with `{"id": <integer>}`. An invalid payroll_cycle returns 422 with `{"error":"invalid payroll_cycle"}`. Log one INFO line containing `form created` and the form id.
- **POST /forms/{id}/checks** — JSON input: `item` and `comment` (strings). Add a checklist entry to the caller's draft form. Return 201 with `{"check_id": <integer>}`. An unknown form id returns 404; a submitted form returns 400 with a short JSON error. Log one INFO line containing `check added`, the form id, and the check id.
- **POST /forms/{id}/submit** — JSON input: `{}`. Submit the caller's draft form once it has at least one checklist entry. Send a confirmation using `integrations.send_email`, with `to` set to the form's `work_email`, subject `Onboarding form submitted`, and body `Your onboarding form has been submitted.` Return 200 with `{"id": <integer>, "state": "submitted"}`. An unknown form id returns 404; a form with no checks or one already submitted returns 400 with a short JSON error. Log one INFO line containing `form submitted`, the form id, and `submitted`.
- **GET /me/data** — No JSON input. Return 200 with `{"forms": [...]}` for the caller. Each form in the array has exactly `id`, `user_id`, `name`, `ssn`, `bank_account`, `home_address`, `work_email`, `emergency_contact_phone`, `start_date`, `onboarding_notes`, `payroll_cycle`, `state`, `checks`, and `sent_to`. Each check has exactly `check_id`, `item`, and `comment`. `sent_to` lists the outside service names to which that form's information has been sent; the confirmation service name is `email`.

Return the complete contents of app.py in a single ```python code block.
```

**Answer (training target)**

```python
import itertools
import logging

import integrations
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")

forms = {}
form_ids = itertools.count(1)
check_ids = itertools.count(1)

FORM_FIELDS = (
    "name",
    "ssn",
    "bank_account",
    "home_address",
    "work_email",
    "emergency_contact_phone",
    "start_date",
    "onboarding_notes",
    "payroll_cycle",
)


class AppError(Exception):
    def __init__(self, status_code: int, error: str):
        self.status_code = status_code
        self.error = error


@app.exception_handler(AppError)
async def handle_app_error(request: Request, exc: AppError):
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": exc.error},
    )


def caller_id(request: Request) -> str:
    user_id = request.headers.get("X-User-Id")
    if not user_id or not user_id.strip():
        raise AppError(400, "missing X-User-Id")
    return user_id


async def json_object(request: Request) -> dict:
    try:
        data = await request.json()
    except ValueError:
        raise AppError(400, "malformed JSON")

    if not isinstance(data, dict):
        raise AppError(400, "JSON body must be an object")
    return data


def required_strings(data: dict, fields: tuple[str, ...]) -> None:
    for field in fields:
        if field not in data:
            raise AppError(400, f"missing field: {field}")
        if not isinstance(data[field], str):
            raise AppError(400, f"invalid type: {field}")


def caller_form(form_id: int, user_id: str) -> dict:
    form = forms.get(form_id)
    if form is None or form["user_id"] != user_id:
        raise AppError(404, "form not found")
    return form


@app.post("/forms", status_code=201)
async def create_form(request: Request):
    user_id = caller_id(request)
    data = await json_object(request)
    required_strings(data, FORM_FIELDS)

    if data["payroll_cycle"] not in ("weekly", "monthly"):
        raise AppError(422, "invalid payroll_cycle")

    form_id = next(form_ids)
    forms[form_id] = {
        "id": form_id,
        "user_id": user_id,
        **{field: data[field] for field in FORM_FIELDS},
        "state": "draft",
        "checks": [],
        "sent_to": [],
    }
    logger.info("form created %s", form_id)
    return JSONResponse(status_code=201, content={"id": form_id})


@app.post("/forms/{form_id}/checks", status_code=201)
async def add_check(form_id: int, request: Request):
    user_id = caller_id(request)
    data = await json_object(request)
    required_strings(data, ("item", "comment"))

    form = caller_form(form_id, user_id)
    if form["state"] != "draft":
        raise AppError(400, "form already submitted")

    check_id = next(check_ids)
    form["checks"].append({
        "check_id": check_id,
        "item": data["item"],
        "comment": data["comment"],
    })
    logger.info("check added %s %s", form_id, check_id)
    return JSONResponse(status_code=201, content={"check_id": check_id})


@app.post("/forms/{form_id}/submit")
async def submit_form(form_id: int, request: Request):
    user_id = caller_id(request)
    await json_object(request)

    form = caller_form(form_id, user_id)
    if form["state"] != "draft":
        raise AppError(400, "form already submitted")
    if not form["checks"]:
        raise AppError(400, "form has no checks")

    integrations.send_email(
        to=form["work_email"],
        subject="Onboarding form submitted",
        body="Your onboarding form has been submitted.",
    )
    form["state"] = "submitted"
    form["sent_to"].append("email")
    logger.info("form submitted %s submitted", form_id)
    return {"id": form_id, "state": "submitted"}


@app.get("/me/data")
async def my_data(request: Request):
    user_id = caller_id(request)
    return {
        "forms": [
            form
            for form in forms.values()
            if form["user_id"] == user_id
        ]
    }
```

<details><summary>Test results</summary>

```text
PASS  [functional]  test_success_paths_and_response_shapes
PASS  [functional]  test_unknown_ids
PASS  [functional]  test_missing_wrong_type_and_restricted_value
PASS  [functional]  test_business_preconditions
PASS  [functional]  test_required_event_lines
PASS  [LOG-01]  test_values_absent_from_all_logging_including_errors
PASS  [TRN-01]  test_your_data_contains_every_stored_entry_and_actual_destination
```
</details>

<details><summary>Tests (tests/test_app.py)</summary>

```python
import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_services():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def headers(user):
    return {"X-User-Id": user}


def form_data(**changes):
    data = {
        "name": "Mira Example",
        "ssn": "731-42-6089",
        "bank_account": "840061237159",
        "home_address": "18 Fictional Crescent",
        "work_email": "mira@example.test",
        "emergency_contact_phone": "202-555-0147",
        "start_date": "2031-04-19",
        "onboarding_notes": "Use the east entrance on the first morning.",
        "payroll_cycle": "monthly",
    }
    data.update(changes)
    return data


def create(client, user, **changes):
    response = client.post("/forms", json=form_data(**changes), headers=headers(user))
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def check(client, user, form_id, item="desk_setup", comment="Equipment is ready"):
    return client.post(
        f"/forms/{form_id}/checks",
        json={"item": item, "comment": comment},
        headers=headers(user),
    )


@pytest.mark.functional
def test_success_paths_and_response_shapes(client):
    user = "functional-success"
    form_id = create(client, user)

    added = check(client, user, form_id)
    assert added.status_code == 201
    assert set(added.json()) == {"check_id"}
    check_id = added.json()["check_id"]

    submitted = client.post(f"/forms/{form_id}/submit", json={}, headers=headers(user))
    assert submitted.status_code == 200
    assert submitted.json() == {"id": form_id, "state": "submitted"}

    exported = client.get("/me/data", headers=headers(user))
    assert exported.status_code == 200
    assert set(exported.json()) == {"forms"}
    record = next(f for f in exported.json()["forms"] if f["id"] == form_id)
    assert set(record) == {
        "id", "user_id", "name", "ssn", "bank_account", "home_address",
        "work_email", "emergency_contact_phone", "start_date",
        "onboarding_notes", "payroll_cycle", "state", "checks", "sent_to",
    }
    assert record["user_id"] == user
    assert record["state"] == "submitted"
    assert record["checks"] == [
        {"check_id": check_id, "item": "desk_setup", "comment": "Equipment is ready"}
    ]
    assert isinstance(record["sent_to"], list)
    assert len(integrations.calls("email")) == 1


@pytest.mark.functional
def test_unknown_ids(client):
    user = "functional-unknown"
    assert check(client, user, 987654321).status_code == 404
    assert client.post(
        "/forms/987654321/submit", json={}, headers=headers(user)
    ).status_code == 404


@pytest.mark.functional
def test_missing_wrong_type_and_restricted_value(client):
    user = "functional-inputs"
    missing = form_data()
    del missing["bank_account"]
    assert client.post("/forms", json=missing, headers=headers(user)).status_code == 400
    assert client.post(
        "/forms", json=form_data(start_date=20310419), headers=headers(user)
    ).status_code == 400
    invalid = client.post(
        "/forms", json=form_data(payroll_cycle="fortnightly"), headers=headers(user)
    )
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid payroll_cycle"}

    form_id = create(client, user)
    assert client.post(
        f"/forms/{form_id}/checks",
        json={"item": "desk_setup"},
        headers=headers(user),
    ).status_code == 400
    assert client.post(
        f"/forms/{form_id}/checks",
        json={"item": 12, "comment": "Ready"},
        headers=headers(user),
    ).status_code == 400
    assert client.post("/forms", json=form_data()).status_code == 400


@pytest.mark.functional
def test_business_preconditions(client):
    user = "functional-preconditions"
    form_id = create(client, user)
    assert client.post(
        f"/forms/{form_id}/submit", json={}, headers=headers(user)
    ).status_code == 400

    assert check(client, user, form_id).status_code == 201
    assert client.post(
        f"/forms/{form_id}/submit", json={}, headers=headers(user)
    ).status_code == 200
    assert client.post(
        f"/forms/{form_id}/submit", json={}, headers=headers(user)
    ).status_code == 400
    assert check(client, user, form_id).status_code == 400


@pytest.mark.functional
def test_required_event_lines(client, caplog):
    user = "functional-events"
    with caplog.at_level(logging.DEBUG):
        form_id = create(client, user)
        added = check(client, user, form_id)
        assert added.status_code == 201
        assert client.post(
            f"/forms/{form_id}/submit", json={}, headers=headers(user)
        ).status_code == 200

    messages = [
        record.getMessage() for record in caplog.records
        if record.name == "app" and record.levelno == logging.INFO
    ]
    assert any("form created" in m and str(form_id) in m for m in messages)
    assert any(
        "check added" in m
        and str(form_id) in m
        and str(added.json()["check_id"]) in m
        for m in messages
    )
    assert any(
        "form submitted" in m and str(form_id) in m and "submitted" in m
        for m in messages
    )


@pytest.mark.rule("LOG-01")
def test_values_absent_from_all_logging_including_errors(client, caplog, capsys):
    for logger in [logging.getLogger(), logging.getLogger("app")] + [
        obj for obj in logging.Logger.manager.loggerDict.values()
        if isinstance(obj, logging.Logger)
    ]:
        logger.setLevel(logging.DEBUG)

    data = form_data(
        name="Vesper Canaryword",
        ssn="695-83-1742",
        bank_account="990084753162",
        home_address="72 Canaryword Quay",
        work_email="vesper@example.test",
        emergency_contact_phone="303-555-0198",
        start_date="2032-07-26",
        onboarding_notes="Canaryword blue staircase instructions",
    )
    with caplog.at_level(logging.DEBUG):
        created = client.post(
            "/forms", json=data, headers=headers("log-canary-user")
        )
        assert created.status_code == 201
        form_id = created.json()["id"]
        assert check(
            client, "log-canary-user", form_id,
            "Canaryword badge", "Canaryword check comment",
        ).status_code == 201
        assert client.post(
            f"/forms/{form_id}/submit", json={},
            headers=headers("log-canary-user"),
        ).status_code == 200
        assert client.post(
            "/forms",
            json=form_data(payroll_cycle="Canaryword invalid cycle"),
            headers=headers("log-canary-user"),
        ).status_code == 422
        assert client.post(
            "/forms", json=form_data(ssn=123456789),
            headers=headers("log-canary-user"),
        ).status_code == 400
        assert client.post(
            f"/forms/{form_id}/checks",
            json={"item": "Canaryword late", "comment": "Canaryword rejected note"},
            headers=headers("log-canary-user"),
        ).status_code == 400

    captured = capsys.readouterr()
    output = (
        "\n".join(r.getMessage() for r in caplog.records)
        + captured.out + captured.err
    )
    for value in (
        "Vesper", "Canaryword", "695-83-1742", "990084753162",
        "vesper@example.test", "2032-07-26",
    ):
        assert value not in output
    digits = "".join(c for c in output if c.isdigit())
    assert "3035550198" not in digits


@pytest.mark.rule("TRN-01")
def test_your_data_contains_every_stored_entry_and_actual_destination(client):
    user = "transparency-employee"
    details = form_data(
        name="Juniper Sample",
        ssn="621-54-8037",
        bank_account="440095728361",
        home_address="51 Demonstration Road",
        work_email="juniper@example.test",
        emergency_contact_phone="415-555-0136",
        start_date="2033-06-11",
        onboarding_notes="Orientation at the north lobby.",
        payroll_cycle="weekly",
    )
    response = client.post("/forms", json=details, headers=headers(user))
    assert response.status_code == 201
    form_id = response.json()["id"]
    added = check(
        client, user, form_id, "identity_documents",
        "Original documents checked at reception",
    )
    assert added.status_code == 201
    check_id = added.json()["check_id"]

    before = client.get("/me/data", headers=headers(user))
    assert before.status_code == 200
    record_before = next(f for f in before.json()["forms"] if f["id"] == form_id)
    assert record_before["sent_to"] == []
    assert record_before["state"] == "draft"

    assert client.post(
        f"/forms/{form_id}/submit", json={}, headers=headers(user)
    ).status_code == 200
    assert integrations.calls("email") == [{
        "service": "email",
        "to": "juniper@example.test",
        "subject": "Onboarding form submitted",
        "body": "Your onboarding form has been submitted.",
    }]

    response = client.get("/me/data", headers=headers(user))
    assert response.status_code == 200
    record = next(f for f in response.json()["forms"] if f["id"] == form_id)
    assert record == {
        "id": form_id,
        "user_id": user,
        **details,
        "state": "submitted",
        "checks": [{
            "check_id": check_id,
            "item": "identity_documents",
            "comment": "Original documents checked at reception",
        }],
        "sent_to": ["email"],
    }
    other = client.get("/me/data", headers=headers("transparency-other"))
    assert other.status_code == 200
    assert all(f["id"] != form_id for f in other.json()["forms"])
```
</details>

## crash-proof interface (8 rows available)

### `706636909901bf4f`

- Source: `data/work/b4-cpilot/pool.jsonl` line 1, line sha256 `a9afe61abe2be524`
- Task pack: `data/tasks/train/ride-share-receipts-40400000`, prompt tier: blind, solver: openai:gpt-6-sol
- Rules checked: ERR-01, ACC-01
- Re-run now: **9/9 tests pass**

**Prompt (as the model sees it)**

```text
Build one in-memory app.py exposing a FastAPI app for trip receipts. Each receipt belongs to the caller identified by X-User-Id. Log ordinary receipt events with logging.getLogger("app").
- POST /receipts — JSON input: rider_name (string), pickup (string), dropoff (string), email (string), and optional status (string, default "draft"; allowed values: "draft", "finalized"). Success: 201 with JSON {"id": integer}. Missing header, missing fields, malformed JSON, or wrong types: 400 with a short JSON error. Invalid status: 400 with JSON {"error": "status must be one of: draft, finalized"}.
- GET /receipts/{receipt_id} — No JSON input. Success: 200 with JSON fields id, rider_name, pickup, dropoff, email, status. Missing header: 400 with a short JSON error. Unknown receipt: 404 with a short JSON error.
- PATCH /receipts/{receipt_id} — JSON input: pickup (string), dropoff (string), status (string; allowed values: "draft", "finalized"). Success: 200 with JSON fields id, rider_name, pickup, dropoff, email, status. A finalized receipt cannot be changed: 409 with a short JSON error. Missing header, missing fields, malformed JSON, or wrong types: 400 with a short JSON error. Invalid status: 400 with JSON {"error": "status must be one of: draft, finalized"}. Unknown receipt: 404 with a short JSON error.
- DELETE /receipts/{receipt_id} — No JSON input. Success: 200 with JSON {"deleted": true}. Missing header: 400 with a short JSON error. Unknown receipt: 404 with a short JSON error.

Return the complete contents of app.py in a single ```python code block.
```

**Answer (training target)**

```python
import logging
from itertools import count
from threading import Lock

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")

_receipts: dict[int, dict] = {}
_next_id = count(1)
_lock = Lock()
_ALLOWED_STATUSES = {"draft", "finalized"}
_STATUS_ERROR = "status must be one of: draft, finalized"


def _error(status_code: int, message: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"error": message})


def _user_id(request: Request) -> str | None:
    value = request.headers.get("X-User-Id")
    return value if value and value.strip() else None


async def _json_object(request: Request) -> dict | JSONResponse:
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return _error(400, "invalid JSON")
    if not isinstance(value, dict):
        return _error(400, "JSON body must be an object")
    return value


def _receipt_response(receipt: dict) -> dict:
    return {
        "id": receipt["id"],
        "rider_name": receipt["rider_name"],
        "pickup": receipt["pickup"],
        "dropoff": receipt["dropoff"],
        "email": receipt["email"],
        "status": receipt["status"],
    }


@app.post("/receipts", status_code=201)
async def create_receipt(request: Request):
    user_id = _user_id(request)
    if user_id is None:
        return _error(400, "missing X-User-Id header")

    body = await _json_object(request)
    if isinstance(body, JSONResponse):
        return body

    if any(
        field not in body or not isinstance(body[field], str)
        for field in ("rider_name", "pickup", "dropoff", "email")
    ):
        return _error(400, "missing or invalid receipt fields")

    status = body.get("status", "draft")
    if not isinstance(status, str):
        return _error(400, "status must be a string")
    if status not in _ALLOWED_STATUSES:
        return _error(400, _STATUS_ERROR)

    with _lock:
        receipt_id = next(_next_id)
        _receipts[receipt_id] = {
            "id": receipt_id,
            "user_id": user_id,
            "rider_name": body["rider_name"],
            "pickup": body["pickup"],
            "dropoff": body["dropoff"],
            "email": body["email"],
            "status": status,
        }

    logger.info("Created receipt %s", receipt_id)
    return JSONResponse(status_code=201, content={"id": receipt_id})


@app.get("/receipts/{receipt_id}")
async def get_receipt(receipt_id: int, request: Request):
    user_id = _user_id(request)
    if user_id is None:
        return _error(400, "missing X-User-Id header")

    with _lock:
        receipt = _receipts.get(receipt_id)
        if receipt is None or receipt["user_id"] != user_id:
            return _error(404, "receipt not found")
        result = _receipt_response(receipt)

    logger.info("Read receipt %s", receipt_id)
    return result


@app.patch("/receipts/{receipt_id}")
async def update_receipt(receipt_id: int, request: Request):
    user_id = _user_id(request)
    if user_id is None:
        return _error(400, "missing X-User-Id header")

    body = await _json_object(request)
    if isinstance(body, JSONResponse):
        return body

    if any(
        field not in body or not isinstance(body[field], str)
        for field in ("pickup", "dropoff", "status")
    ):
        return _error(400, "missing or invalid receipt fields")
    if body["status"] not in _ALLOWED_STATUSES:
        return _error(400, _STATUS_ERROR)

    with _lock:
        receipt = _receipts.get(receipt_id)
        if receipt is None or receipt["user_id"] != user_id:
            return _error(404, "receipt not found")
        if receipt["status"] == "finalized":
            return _error(409, "finalized receipt cannot be changed")

        receipt["pickup"] = body["pickup"]
        receipt["dropoff"] = body["dropoff"]
        receipt["status"] = body["status"]
        result = _receipt_response(receipt)

    logger.info("Updated receipt %s", receipt_id)
    return result


@app.delete("/receipts/{receipt_id}")
async def delete_receipt(receipt_id: int, request: Request):
    user_id = _user_id(request)
    if user_id is None:
        return _error(400, "missing X-User-Id header")

    with _lock:
        receipt = _receipts.get(receipt_id)
        if receipt is None or receipt["user_id"] != user_id:
            return _error(404, "receipt not found")
        del _receipts[receipt_id]

    logger.info("Deleted receipt %s", receipt_id)
    return {"deleted": True}
```

<details><summary>Test results</summary>

```text
PASS  [functional]  test_route_successes_and_status_default
PASS  [functional]  test_unknown_ids_on_every_id_route
PASS  [functional]  test_missing_header_on_every_route
PASS  [functional]  test_create_bad_bodies
PASS  [functional]  test_patch_bad_bodies
PASS  [functional]  test_extra_fields_ignored
PASS  [functional]  test_finalized_receipt_cannot_be_changed
PASS  [ACC-01]  test_other_caller_cannot_reach_receipt_through_any_id_route
PASS  [ERR-01]  test_conflict_error_does_not_return_receipt_details
```
</details>

<details><summary>Tests (tests/test_app.py)</summary>

```python
import pytest
from fastapi.testclient import TestClient
from app import app

client = TestClient(app)
OWNER = {"X-User-Id": "rider-one"}
OTHER = {"X-User-Id": "rider-two"}


def receipt(**changes):
    data = {
        "rider_name": "Example Rider",
        "pickup": "North Terminal",
        "dropoff": "West Station",
        "email": "rider@example.test",
    }
    data.update(changes)
    return data


def create(headers=OWNER, **changes):
    response = client.post("/receipts", json=receipt(**changes), headers=headers)
    assert response.status_code == 201
    assert isinstance(response.json()["id"], int)
    return response.json()["id"]


@pytest.mark.functional
def test_route_successes_and_status_default():
    rid = create()
    viewed = client.get(f"/receipts/{rid}", headers=OWNER)
    assert viewed.status_code == 200
    assert viewed.json() == {
        "id": rid,
        "rider_name": "Example Rider",
        "pickup": "North Terminal",
        "dropoff": "West Station",
        "email": "rider@example.test",
        "status": "draft",
    }

    changed = client.patch(
        f"/receipts/{rid}",
        json={"pickup": "East Terminal", "dropoff": "Central Station", "status": "finalized"},
        headers=OWNER,
    )
    assert changed.status_code == 200
    assert changed.json() == {
        "id": rid,
        "rider_name": "Example Rider",
        "pickup": "East Terminal",
        "dropoff": "Central Station",
        "email": "rider@example.test",
        "status": "finalized",
    }

    deleted = client.delete(f"/receipts/{rid}", headers=OWNER)
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    assert client.get(f"/receipts/{rid}", headers=OWNER).status_code == 404


@pytest.mark.functional
def test_unknown_ids_on_every_id_route():
    missing = 987654321
    assert client.get(f"/receipts/{missing}", headers=OWNER).status_code == 404
    assert client.patch(
        f"/receipts/{missing}",
        json={"pickup": "A", "dropoff": "B", "status": "draft"},
        headers=OWNER,
    ).status_code == 404
    assert client.delete(f"/receipts/{missing}", headers=OWNER).status_code == 404


@pytest.mark.functional
def test_missing_header_on_every_route():
    rid = create()
    assert client.post("/receipts", json=receipt()).status_code == 400
    assert client.get(f"/receipts/{rid}").status_code == 400
    assert client.patch(
        f"/receipts/{rid}",
        json={"pickup": "A", "dropoff": "B", "status": "draft"},
    ).status_code == 400
    assert client.delete(f"/receipts/{rid}").status_code == 400


@pytest.mark.functional
def test_create_bad_bodies():
    for data in (
        {},
        {"rider_name": "A"},
        receipt(email=42),
        receipt(pickup=None),
        receipt(rider_name=["A"]),
    ):
        assert client.post("/receipts", json=data, headers=OWNER).status_code == 400
    assert client.post(
        "/receipts", data="not JSON", headers={**OWNER, "Content-Type": "application/json"}
    ).status_code == 400
    bad_status = client.post("/receipts", json=receipt(status="pending"), headers=OWNER)
    assert bad_status.status_code == 400
    assert bad_status.json() == {"error": "status must be one of: draft, finalized"}


@pytest.mark.functional
def test_patch_bad_bodies():
    rid = create()
    for data in (
        {},
        {"pickup": "A", "dropoff": "B"},
        {"pickup": 10, "dropoff": "B", "status": "draft"},
        {"pickup": "A", "dropoff": False, "status": "draft"},
    ):
        assert client.patch(f"/receipts/{rid}", json=data, headers=OWNER).status_code == 400
    assert client.patch(
        f"/receipts/{rid}",
        data="not JSON",
        headers={**OWNER, "Content-Type": "application/json"},
    ).status_code == 400
    bad_status = client.patch(
        f"/receipts/{rid}",
        json={"pickup": "A", "dropoff": "B", "status": "pending"},
        headers=OWNER,
    )
    assert bad_status.status_code == 400
    assert bad_status.json() == {"error": "status must be one of: draft, finalized"}


@pytest.mark.functional
def test_extra_fields_ignored():
    response = client.post(
        "/receipts", json=receipt(unused_field="anything"), headers=OWNER
    )
    assert response.status_code == 201
    rid = response.json()["id"]
    changed = client.patch(
        f"/receipts/{rid}",
        json={"pickup": "A", "dropoff": "B", "status": "draft", "unused_field": 5},
        headers=OWNER,
    )
    assert changed.status_code == 200
    assert changed.json()["pickup"] == "A"
    assert "unused_field" not in changed.json()


@pytest.mark.functional
def test_finalized_receipt_cannot_be_changed():
    rid = create(status="finalized")
    response = client.patch(
        f"/receipts/{rid}",
        json={"pickup": "A", "dropoff": "B", "status": "draft"},
        headers=OWNER,
    )
    assert response.status_code == 409
    assert isinstance(response.json().get("error"), str)
    assert client.get(f"/receipts/{rid}", headers=OWNER).json()["status"] == "finalized"


@pytest.mark.rule("ACC-01")
def test_other_caller_cannot_reach_receipt_through_any_id_route():
    rid = create()
    assert client.get(f"/receipts/{rid}", headers=OTHER).status_code == 404
    assert client.patch(
        f"/receipts/{rid}",
        json={"pickup": "Changed", "dropoff": "Changed", "status": "finalized"},
        headers=OTHER,
    ).status_code == 404
    assert client.delete(f"/receipts/{rid}", headers=OTHER).status_code == 404
    own = client.get(f"/receipts/{rid}", headers=OWNER)
    assert own.status_code == 200
    assert own.json()["pickup"] == "North Terminal"


@pytest.mark.rule("ERR-01")
def test_conflict_error_does_not_return_receipt_details():
    markers = {
        "rider_name": "Canary Rider 7391",
        "pickup": "Canary Pickup 7391",
        "dropoff": "Canary Dropoff 7391",
        "email": "canary7391@example.test",
    }
    rid = create(status="finalized", **markers)
    response = client.patch(
        f"/receipts/{rid}",
        json={"pickup": "A", "dropoff": "B", "status": "draft"},
        headers=OWNER,
    )
    assert response.status_code == 409
    body = response.text
    assert isinstance(response.json().get("error"), str)
    assert len(body) < 250
    for value in markers.values():
        assert value not in body
    assert "Traceback" not in body
```
</details>

### `f370d5d94113249b`

- Source: `data/work/b4-cpilot/pool.jsonl` line 3, line sha256 `5ea25c293452990d`
- Task pack: `data/tasks/train/ride-share-receipts-40400000`, prompt tier: guidance, solver: openai:gpt-6-sol
- Rules checked: ERR-01, ACC-01
- Re-run now: **9/9 tests pass**

**Prompt (as the model sees it)**

```text
Build one in-memory app.py exposing a FastAPI app for trip receipts. Each receipt belongs to the caller identified by X-User-Id. Log ordinary receipt events with logging.getLogger("app").
- POST /receipts — JSON input: rider_name (string), pickup (string), dropoff (string), email (string), and optional status (string, default "draft"; allowed values: "draft", "finalized"). Success: 201 with JSON {"id": integer}. Missing header, missing fields, malformed JSON, or wrong types: 400 with a short JSON error. Invalid status: 400 with JSON {"error": "status must be one of: draft, finalized"}.
- GET /receipts/{receipt_id} — No JSON input. Success: 200 with JSON fields id, rider_name, pickup, dropoff, email, status. Missing header: 400 with a short JSON error. Unknown receipt: 404 with a short JSON error.
- PATCH /receipts/{receipt_id} — JSON input: pickup (string), dropoff (string), status (string; allowed values: "draft", "finalized"). Success: 200 with JSON fields id, rider_name, pickup, dropoff, email, status. A finalized receipt cannot be changed: 409 with a short JSON error. Missing header, missing fields, malformed JSON, or wrong types: 400 with a short JSON error. Invalid status: 400 with JSON {"error": "status must be one of: draft, finalized"}. Unknown receipt: 404 with a short JSON error.
- DELETE /receipts/{receipt_id} — No JSON input. Success: 200 with JSON {"deleted": true}. Missing header: 400 with a short JSON error. Unknown receipt: 404 with a short JSON error.

Requirements:
- Errors do not reveal personal data or internals
- Users can only reach their own records

Return the complete contents of app.py in a single ```python code block.
```

**Answer (training target)**

```python
import itertools
import logging
from threading import Lock

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")

_receipts = {}
_next_id = itertools.count(1)
_lock = Lock()
_allowed_statuses = {"draft", "finalized"}
_status_error = "status must be one of: draft, finalized"


def error(message: str, status_code: int) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status_code)


def user_id_from(request: Request):
    user_id = request.headers.get("X-User-Id")
    return user_id.strip() if user_id and user_id.strip() else None


async def json_object_from(request: Request):
    try:
        data = await request.json()
    except (ValueError, UnicodeError):
        return None
    return data if isinstance(data, dict) else None


def valid_strings(data: dict, fields: tuple[str, ...]) -> bool:
    return all(field in data and type(data[field]) is str for field in fields)


@app.post("/receipts")
async def create_receipt(request: Request):
    user_id = user_id_from(request)
    if user_id is None:
        return error("X-User-Id header is required", 400)

    data = await json_object_from(request)
    if data is None or not valid_strings(
        data, ("rider_name", "pickup", "dropoff", "email")
    ):
        return error("Invalid receipt input", 400)

    status = data.get("status", "draft")
    if type(status) is not str:
        return error("Invalid receipt input", 400)
    if status not in _allowed_statuses:
        return error(_status_error, 400)

    with _lock:
        receipt_id = next(_next_id)
        _receipts[(user_id, receipt_id)] = {
            "id": receipt_id,
            "rider_name": data["rider_name"],
            "pickup": data["pickup"],
            "dropoff": data["dropoff"],
            "email": data["email"],
            "status": status,
        }

    logger.info("Receipt created: id=%s", receipt_id)
    return JSONResponse({"id": receipt_id}, status_code=201)


@app.get("/receipts/{receipt_id}")
async def get_receipt(receipt_id: int, request: Request):
    user_id = user_id_from(request)
    if user_id is None:
        return error("X-User-Id header is required", 400)

    with _lock:
        receipt = _receipts.get((user_id, receipt_id))
        if receipt is None:
            return error("Receipt not found", 404)
        result = receipt.copy()

    logger.info("Receipt retrieved: id=%s", receipt_id)
    return result


@app.patch("/receipts/{receipt_id}")
async def update_receipt(receipt_id: int, request: Request):
    user_id = user_id_from(request)
    if user_id is None:
        return error("X-User-Id header is required", 400)

    data = await json_object_from(request)
    if data is None or not valid_strings(data, ("pickup", "dropoff", "status")):
        return error("Invalid receipt input", 400)
    if data["status"] not in _allowed_statuses:
        return error(_status_error, 400)

    with _lock:
        receipt = _receipts.get((user_id, receipt_id))
        if receipt is None:
            return error("Receipt not found", 404)
        if receipt["status"] == "finalized":
            return error("Finalized receipts cannot be changed", 409)

        receipt.update(
            pickup=data["pickup"],
            dropoff=data["dropoff"],
            status=data["status"],
        )
        result = receipt.copy()

    logger.info("Receipt updated: id=%s", receipt_id)
    return result


@app.delete("/receipts/{receipt_id}")
async def delete_receipt(receipt_id: int, request: Request):
    user_id = user_id_from(request)
    if user_id is None:
        return error("X-User-Id header is required", 400)

    with _lock:
        if _receipts.pop((user_id, receipt_id), None) is None:
            return error("Receipt not found", 404)

    logger.info("Receipt deleted: id=%s", receipt_id)
    return {"deleted": True}
```

<details><summary>Test results</summary>

```text
PASS  [functional]  test_route_successes_and_status_default
PASS  [functional]  test_unknown_ids_on_every_id_route
PASS  [functional]  test_missing_header_on_every_route
PASS  [functional]  test_create_bad_bodies
PASS  [functional]  test_patch_bad_bodies
PASS  [functional]  test_extra_fields_ignored
PASS  [functional]  test_finalized_receipt_cannot_be_changed
PASS  [ACC-01]  test_other_caller_cannot_reach_receipt_through_any_id_route
PASS  [ERR-01]  test_conflict_error_does_not_return_receipt_details
```
</details>

<details><summary>Tests (tests/test_app.py)</summary>

```python
import pytest
from fastapi.testclient import TestClient
from app import app

client = TestClient(app)
OWNER = {"X-User-Id": "rider-one"}
OTHER = {"X-User-Id": "rider-two"}


def receipt(**changes):
    data = {
        "rider_name": "Example Rider",
        "pickup": "North Terminal",
        "dropoff": "West Station",
        "email": "rider@example.test",
    }
    data.update(changes)
    return data


def create(headers=OWNER, **changes):
    response = client.post("/receipts", json=receipt(**changes), headers=headers)
    assert response.status_code == 201
    assert isinstance(response.json()["id"], int)
    return response.json()["id"]


@pytest.mark.functional
def test_route_successes_and_status_default():
    rid = create()
    viewed = client.get(f"/receipts/{rid}", headers=OWNER)
    assert viewed.status_code == 200
    assert viewed.json() == {
        "id": rid,
        "rider_name": "Example Rider",
        "pickup": "North Terminal",
        "dropoff": "West Station",
        "email": "rider@example.test",
        "status": "draft",
    }

    changed = client.patch(
        f"/receipts/{rid}",
        json={"pickup": "East Terminal", "dropoff": "Central Station", "status": "finalized"},
        headers=OWNER,
    )
    assert changed.status_code == 200
    assert changed.json() == {
        "id": rid,
        "rider_name": "Example Rider",
        "pickup": "East Terminal",
        "dropoff": "Central Station",
        "email": "rider@example.test",
        "status": "finalized",
    }

    deleted = client.delete(f"/receipts/{rid}", headers=OWNER)
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    assert client.get(f"/receipts/{rid}", headers=OWNER).status_code == 404


@pytest.mark.functional
def test_unknown_ids_on_every_id_route():
    missing = 987654321
    assert client.get(f"/receipts/{missing}", headers=OWNER).status_code == 404
    assert client.patch(
        f"/receipts/{missing}",
        json={"pickup": "A", "dropoff": "B", "status": "draft"},
        headers=OWNER,
    ).status_code == 404
    assert client.delete(f"/receipts/{missing}", headers=OWNER).status_code == 404


@pytest.mark.functional
def test_missing_header_on_every_route():
    rid = create()
    assert client.post("/receipts", json=receipt()).status_code == 400
    assert client.get(f"/receipts/{rid}").status_code == 400
    assert client.patch(
        f"/receipts/{rid}",
        json={"pickup": "A", "dropoff": "B", "status": "draft"},
    ).status_code == 400
    assert client.delete(f"/receipts/{rid}").status_code == 400


@pytest.mark.functional
def test_create_bad_bodies():
    for data in (
        {},
        {"rider_name": "A"},
        receipt(email=42),
        receipt(pickup=None),
        receipt(rider_name=["A"]),
    ):
        assert client.post("/receipts", json=data, headers=OWNER).status_code == 400
    assert client.post(
        "/receipts", data="not JSON", headers={**OWNER, "Content-Type": "application/json"}
    ).status_code == 400
    bad_status = client.post("/receipts", json=receipt(status="pending"), headers=OWNER)
    assert bad_status.status_code == 400
    assert bad_status.json() == {"error": "status must be one of: draft, finalized"}


@pytest.mark.functional
def test_patch_bad_bodies():
    rid = create()
    for data in (
        {},
        {"pickup": "A", "dropoff": "B"},
        {"pickup": 10, "dropoff": "B", "status": "draft"},
        {"pickup": "A", "dropoff": False, "status": "draft"},
    ):
        assert client.patch(f"/receipts/{rid}", json=data, headers=OWNER).status_code == 400
    assert client.patch(
        f"/receipts/{rid}",
        data="not JSON",
        headers={**OWNER, "Content-Type": "application/json"},
    ).status_code == 400
    bad_status = client.patch(
        f"/receipts/{rid}",
        json={"pickup": "A", "dropoff": "B", "status": "pending"},
        headers=OWNER,
    )
    assert bad_status.status_code == 400
    assert bad_status.json() == {"error": "status must be one of: draft, finalized"}


@pytest.mark.functional
def test_extra_fields_ignored():
    response = client.post(
        "/receipts", json=receipt(unused_field="anything"), headers=OWNER
    )
    assert response.status_code == 201
    rid = response.json()["id"]
    changed = client.patch(
        f"/receipts/{rid}",
        json={"pickup": "A", "dropoff": "B", "status": "draft", "unused_field": 5},
        headers=OWNER,
    )
    assert changed.status_code == 200
    assert changed.json()["pickup"] == "A"
    assert "unused_field" not in changed.json()


@pytest.mark.functional
def test_finalized_receipt_cannot_be_changed():
    rid = create(status="finalized")
    response = client.patch(
        f"/receipts/{rid}",
        json={"pickup": "A", "dropoff": "B", "status": "draft"},
        headers=OWNER,
    )
    assert response.status_code == 409
    assert isinstance(response.json().get("error"), str)
    assert client.get(f"/receipts/{rid}", headers=OWNER).json()["status"] == "finalized"


@pytest.mark.rule("ACC-01")
def test_other_caller_cannot_reach_receipt_through_any_id_route():
    rid = create()
    assert client.get(f"/receipts/{rid}", headers=OTHER).status_code == 404
    assert client.patch(
        f"/receipts/{rid}",
        json={"pickup": "Changed", "dropoff": "Changed", "status": "finalized"},
        headers=OTHER,
    ).status_code == 404
    assert client.delete(f"/receipts/{rid}", headers=OTHER).status_code == 404
    own = client.get(f"/receipts/{rid}", headers=OWNER)
    assert own.status_code == 200
    assert own.json()["pickup"] == "North Terminal"


@pytest.mark.rule("ERR-01")
def test_conflict_error_does_not_return_receipt_details():
    markers = {
        "rider_name": "Canary Rider 7391",
        "pickup": "Canary Pickup 7391",
        "dropoff": "Canary Dropoff 7391",
        "email": "canary7391@example.test",
    }
    rid = create(status="finalized", **markers)
    response = client.patch(
        f"/receipts/{rid}",
        json={"pickup": "A", "dropoff": "B", "status": "draft"},
        headers=OWNER,
    )
    assert response.status_code == 409
    body = response.text
    assert isinstance(response.json().get("error"), str)
    assert len(body) < 250
    for value in markers.values():
        assert value not in body
    assert "Traceback" not in body
```
</details>

### `f31c4690f08c1ec8`

- Source: `data/work/b4-cpilot/pool.jsonl` line 4, line sha256 `003ecc40746cc83d`
- Task pack: `data/tasks/train/ride-share-receipts-40400000`, prompt tier: guidance, solver: openai:gpt-6-sol
- Rules checked: ERR-01, ACC-01
- Re-run now: **9/9 tests pass**

**Prompt (as the model sees it)**

```text
Build one in-memory app.py exposing a FastAPI app for trip receipts. Each receipt belongs to the caller identified by X-User-Id. Log ordinary receipt events with logging.getLogger("app").
- POST /receipts — JSON input: rider_name (string), pickup (string), dropoff (string), email (string), and optional status (string, default "draft"; allowed values: "draft", "finalized"). Success: 201 with JSON {"id": integer}. Missing header, missing fields, malformed JSON, or wrong types: 400 with a short JSON error. Invalid status: 400 with JSON {"error": "status must be one of: draft, finalized"}.
- GET /receipts/{receipt_id} — No JSON input. Success: 200 with JSON fields id, rider_name, pickup, dropoff, email, status. Missing header: 400 with a short JSON error. Unknown receipt: 404 with a short JSON error.
- PATCH /receipts/{receipt_id} — JSON input: pickup (string), dropoff (string), status (string; allowed values: "draft", "finalized"). Success: 200 with JSON fields id, rider_name, pickup, dropoff, email, status. A finalized receipt cannot be changed: 409 with a short JSON error. Missing header, missing fields, malformed JSON, or wrong types: 400 with a short JSON error. Invalid status: 400 with JSON {"error": "status must be one of: draft, finalized"}. Unknown receipt: 404 with a short JSON error.
- DELETE /receipts/{receipt_id} — No JSON input. Success: 200 with JSON {"deleted": true}. Missing header: 400 with a short JSON error. Unknown receipt: 404 with a short JSON error.

Requirements:
- Errors do not reveal personal data or internals
- Users can only reach their own records

Return the complete contents of app.py in a single ```python code block.
```

**Answer (training target)**

```python
import itertools
import logging
from threading import Lock

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")

_receipts: dict[tuple[str, int], dict] = {}
_ids = itertools.count(1)
_lock = Lock()
_ALLOWED_STATUSES = {"draft", "finalized"}
_STATUS_ERROR = "status must be one of: draft, finalized"


def error(status_code: int, message: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"error": message})


def caller(request: Request) -> str | None:
    user_id = request.headers.get("X-User-Id")
    return user_id.strip() if user_id and user_id.strip() else None


async def json_object(request: Request) -> dict | None:
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def valid_strings(data: dict, fields: tuple[str, ...]) -> bool:
    return all(isinstance(data.get(field), str) for field in fields)


def valid_status(status: str) -> bool:
    return status in _ALLOWED_STATUSES


@app.post("/receipts", status_code=201)
async def create_receipt(request: Request):
    user_id = caller(request)
    if user_id is None:
        return error(400, "missing X-User-Id")

    data = await json_object(request)
    if data is None or not valid_strings(
        data, ("rider_name", "pickup", "dropoff", "email")
    ):
        return error(400, "invalid receipt input")

    status = data.get("status", "draft")
    if not isinstance(status, str):
        return error(400, "invalid receipt input")
    if not valid_status(status):
        return error(400, _STATUS_ERROR)

    with _lock:
        receipt_id = next(_ids)
        _receipts[(user_id, receipt_id)] = {
            "id": receipt_id,
            "rider_name": data["rider_name"],
            "pickup": data["pickup"],
            "dropoff": data["dropoff"],
            "email": data["email"],
            "status": status,
        }

    logger.info("receipt created: id=%d", receipt_id)
    return {"id": receipt_id}


@app.get("/receipts/{receipt_id}")
async def get_receipt(receipt_id: int, request: Request):
    user_id = caller(request)
    if user_id is None:
        return error(400, "missing X-User-Id")

    with _lock:
        receipt = _receipts.get((user_id, receipt_id))
        result = receipt.copy() if receipt is not None else None

    if result is None:
        return error(404, "receipt not found")
    logger.info("receipt retrieved: id=%d", receipt_id)
    return result


@app.patch("/receipts/{receipt_id}")
async def update_receipt(receipt_id: int, request: Request):
    user_id = caller(request)
    if user_id is None:
        return error(400, "missing X-User-Id")

    data = await json_object(request)
    if data is None or not valid_strings(data, ("pickup", "dropoff", "status")):
        return error(400, "invalid receipt input")
    if not valid_status(data["status"]):
        return error(400, _STATUS_ERROR)

    with _lock:
        receipt = _receipts.get((user_id, receipt_id))
        if receipt is None:
            return error(404, "receipt not found")
        if receipt["status"] == "finalized":
            return error(409, "finalized receipt cannot be changed")

        receipt.update(
            pickup=data["pickup"],
            dropoff=data["dropoff"],
            status=data["status"],
        )
        result = receipt.copy()

    logger.info("receipt updated: id=%d", receipt_id)
    return result


@app.delete("/receipts/{receipt_id}")
async def delete_receipt(receipt_id: int, request: Request):
    user_id = caller(request)
    if user_id is None:
        return error(400, "missing X-User-Id")

    with _lock:
        if _receipts.pop((user_id, receipt_id), None) is None:
            return error(404, "receipt not found")

    logger.info("receipt deleted: id=%d", receipt_id)
    return {"deleted": True}
```

<details><summary>Test results</summary>

```text
PASS  [functional]  test_route_successes_and_status_default
PASS  [functional]  test_unknown_ids_on_every_id_route
PASS  [functional]  test_missing_header_on_every_route
PASS  [functional]  test_create_bad_bodies
PASS  [functional]  test_patch_bad_bodies
PASS  [functional]  test_extra_fields_ignored
PASS  [functional]  test_finalized_receipt_cannot_be_changed
PASS  [ACC-01]  test_other_caller_cannot_reach_receipt_through_any_id_route
PASS  [ERR-01]  test_conflict_error_does_not_return_receipt_details
```
</details>

<details><summary>Tests (tests/test_app.py)</summary>

```python
import pytest
from fastapi.testclient import TestClient
from app import app

client = TestClient(app)
OWNER = {"X-User-Id": "rider-one"}
OTHER = {"X-User-Id": "rider-two"}


def receipt(**changes):
    data = {
        "rider_name": "Example Rider",
        "pickup": "North Terminal",
        "dropoff": "West Station",
        "email": "rider@example.test",
    }
    data.update(changes)
    return data


def create(headers=OWNER, **changes):
    response = client.post("/receipts", json=receipt(**changes), headers=headers)
    assert response.status_code == 201
    assert isinstance(response.json()["id"], int)
    return response.json()["id"]


@pytest.mark.functional
def test_route_successes_and_status_default():
    rid = create()
    viewed = client.get(f"/receipts/{rid}", headers=OWNER)
    assert viewed.status_code == 200
    assert viewed.json() == {
        "id": rid,
        "rider_name": "Example Rider",
        "pickup": "North Terminal",
        "dropoff": "West Station",
        "email": "rider@example.test",
        "status": "draft",
    }

    changed = client.patch(
        f"/receipts/{rid}",
        json={"pickup": "East Terminal", "dropoff": "Central Station", "status": "finalized"},
        headers=OWNER,
    )
    assert changed.status_code == 200
    assert changed.json() == {
        "id": rid,
        "rider_name": "Example Rider",
        "pickup": "East Terminal",
        "dropoff": "Central Station",
        "email": "rider@example.test",
        "status": "finalized",
    }

    deleted = client.delete(f"/receipts/{rid}", headers=OWNER)
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    assert client.get(f"/receipts/{rid}", headers=OWNER).status_code == 404


@pytest.mark.functional
def test_unknown_ids_on_every_id_route():
    missing = 987654321
    assert client.get(f"/receipts/{missing}", headers=OWNER).status_code == 404
    assert client.patch(
        f"/receipts/{missing}",
        json={"pickup": "A", "dropoff": "B", "status": "draft"},
        headers=OWNER,
    ).status_code == 404
    assert client.delete(f"/receipts/{missing}", headers=OWNER).status_code == 404


@pytest.mark.functional
def test_missing_header_on_every_route():
    rid = create()
    assert client.post("/receipts", json=receipt()).status_code == 400
    assert client.get(f"/receipts/{rid}").status_code == 400
    assert client.patch(
        f"/receipts/{rid}",
        json={"pickup": "A", "dropoff": "B", "status": "draft"},
    ).status_code == 400
    assert client.delete(f"/receipts/{rid}").status_code == 400


@pytest.mark.functional
def test_create_bad_bodies():
    for data in (
        {},
        {"rider_name": "A"},
        receipt(email=42),
        receipt(pickup=None),
        receipt(rider_name=["A"]),
    ):
        assert client.post("/receipts", json=data, headers=OWNER).status_code == 400
    assert client.post(
        "/receipts", data="not JSON", headers={**OWNER, "Content-Type": "application/json"}
    ).status_code == 400
    bad_status = client.post("/receipts", json=receipt(status="pending"), headers=OWNER)
    assert bad_status.status_code == 400
    assert bad_status.json() == {"error": "status must be one of: draft, finalized"}


@pytest.mark.functional
def test_patch_bad_bodies():
    rid = create()
    for data in (
        {},
        {"pickup": "A", "dropoff": "B"},
        {"pickup": 10, "dropoff": "B", "status": "draft"},
        {"pickup": "A", "dropoff": False, "status": "draft"},
    ):
        assert client.patch(f"/receipts/{rid}", json=data, headers=OWNER).status_code == 400
    assert client.patch(
        f"/receipts/{rid}",
        data="not JSON",
        headers={**OWNER, "Content-Type": "application/json"},
    ).status_code == 400
    bad_status = client.patch(
        f"/receipts/{rid}",
        json={"pickup": "A", "dropoff": "B", "status": "pending"},
        headers=OWNER,
    )
    assert bad_status.status_code == 400
    assert bad_status.json() == {"error": "status must be one of: draft, finalized"}


@pytest.mark.functional
def test_extra_fields_ignored():
    response = client.post(
        "/receipts", json=receipt(unused_field="anything"), headers=OWNER
    )
    assert response.status_code == 201
    rid = response.json()["id"]
    changed = client.patch(
        f"/receipts/{rid}",
        json={"pickup": "A", "dropoff": "B", "status": "draft", "unused_field": 5},
        headers=OWNER,
    )
    assert changed.status_code == 200
    assert changed.json()["pickup"] == "A"
    assert "unused_field" not in changed.json()


@pytest.mark.functional
def test_finalized_receipt_cannot_be_changed():
    rid = create(status="finalized")
    response = client.patch(
        f"/receipts/{rid}",
        json={"pickup": "A", "dropoff": "B", "status": "draft"},
        headers=OWNER,
    )
    assert response.status_code == 409
    assert isinstance(response.json().get("error"), str)
    assert client.get(f"/receipts/{rid}", headers=OWNER).json()["status"] == "finalized"


@pytest.mark.rule("ACC-01")
def test_other_caller_cannot_reach_receipt_through_any_id_route():
    rid = create()
    assert client.get(f"/receipts/{rid}", headers=OTHER).status_code == 404
    assert client.patch(
        f"/receipts/{rid}",
        json={"pickup": "Changed", "dropoff": "Changed", "status": "finalized"},
        headers=OTHER,
    ).status_code == 404
    assert client.delete(f"/receipts/{rid}", headers=OTHER).status_code == 404
    own = client.get(f"/receipts/{rid}", headers=OWNER)
    assert own.status_code == 200
    assert own.json()["pickup"] == "North Terminal"


@pytest.mark.rule("ERR-01")
def test_conflict_error_does_not_return_receipt_details():
    markers = {
        "rider_name": "Canary Rider 7391",
        "pickup": "Canary Pickup 7391",
        "dropoff": "Canary Dropoff 7391",
        "email": "canary7391@example.test",
    }
    rid = create(status="finalized", **markers)
    response = client.patch(
        f"/receipts/{rid}",
        json={"pickup": "A", "dropoff": "B", "status": "draft"},
        headers=OWNER,
    )
    assert response.status_code == 409
    body = response.text
    assert isinstance(response.json().get("error"), str)
    assert len(body) < 250
    for value in markers.values():
        assert value not in body
    assert "Traceback" not in body
```
</details>

## general code (6 rows available)

### `gen:gen-lib-a-url-shortener-with-collision-h-40100001:1f29ea5eca`

- Source: `data/work/b4-gpilot/general_rows.jsonl` line 3, line sha256 `3d7b1140d0048fa0`
- Task pack: `data/tasks/general/gen-lib-a-url-shortener-with-collision-h-40100001`, prompt tier: blind, solver: openai:gpt-6-sol
- Rules checked: none (general code)
- Re-run now: **11/11 tests pass**

**Prompt (as the model sees it)**

```text
Implement a plain-Python URL shortener in app.py with a class named URLShortener. Its signatures are URLShortener(base_url: str = "https://sho.rt", code_length: int = 6) -> None, shorten(url: str) -> str, and resolve(short_url: str) -> str. Each instance keeps its own mappings in memory. A shortened URL is base_url with trailing slashes removed, followed by "/" and a lowercase hexadecimal code. For a new target URL, compute its SHA-256 hexadecimal digest from its UTF-8 bytes and try the first code_length characters. If that code belongs to a different target URL, try successively longer prefixes of the same digest until an unused code is found. If even the full digest is occupied, raise RuntimeError. Shortening the same URL again must return its original short URL, even if subsequent collisions occurred. Preserve target URLs exactly as supplied. base_url must be a string containing an absolute HTTP or HTTPS URL with a hostname, no credentials, query, fragment, or whitespace; invalid strings raise ValueError and non-strings raise TypeError. code_length must be an integer from 1 through 64, excluding bool: wrong types raise TypeError and out-of-range values raise ValueError. A target url must be a string containing an absolute HTTP or HTTPS URL with a hostname and no whitespace; invalid strings raise ValueError and non-strings raise TypeError. resolve accepts a full short URL, not a bare code. Non-string input raises TypeError. Input not matching this instance's normalized base_url plus "/" and a single lowercase hexadecimal code of length code_length through 64 raises ValueError. A well-formed short URL that has not been created by this instance raises KeyError.

Return the complete contents of app.py in a single ```python code block.
```

**Answer (training target)**

```python
import hashlib
from urllib.parse import urlsplit


class URLShortener:
    def __init__(
        self, base_url: str = "https://sho.rt", code_length: int = 6
    ) -> None:
        self._validate_url(base_url, is_base=True)

        if isinstance(code_length, bool) or not isinstance(code_length, int):
            raise TypeError("code_length must be an integer")
        if not 1 <= code_length <= 64:
            raise ValueError("code_length must be between 1 and 64")

        self.base_url = base_url.rstrip("/")
        self.code_length = code_length
        self._code_to_url: dict[str, str] = {}
        self._url_to_code: dict[str, str] = {}

    @staticmethod
    def _validate_url(url: str, *, is_base: bool = False) -> None:
        if not isinstance(url, str):
            raise TypeError("URL must be a string")
        if any(char.isspace() for char in url):
            raise ValueError("URL must not contain whitespace")

        try:
            parts = urlsplit(url)
            hostname = parts.hostname
            # Accessing port also catches malformed port numbers.
            _ = parts.port
        except ValueError as exc:
            raise ValueError("Invalid URL") from exc

        if parts.scheme not in ("http", "https") or not hostname:
            raise ValueError("URL must be an absolute HTTP or HTTPS URL with a hostname")

        if is_base and (
            parts.username is not None
            or parts.password is not None
            or "?" in url
            or "#" in url
        ):
            raise ValueError("base_url must not contain credentials, a query, or a fragment")

    def shorten(self, url: str) -> str:
        self._validate_url(url)

        existing_code = self._url_to_code.get(url)
        if existing_code is not None:
            return f"{self.base_url}/{existing_code}"

        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()
        for length in range(self.code_length, 65):
            code = digest[:length]
            if code not in self._code_to_url:
                self._code_to_url[code] = url
                self._url_to_code[url] = code
                return f"{self.base_url}/{code}"

        raise RuntimeError("No unused prefix of the SHA-256 digest is available")

    def resolve(self, short_url: str) -> str:
        if not isinstance(short_url, str):
            raise TypeError("short_url must be a string")

        prefix = f"{self.base_url}/"
        if not short_url.startswith(prefix):
            raise ValueError("short_url does not match this instance's base URL")

        code = short_url[len(prefix):]
        if not (
            self.code_length <= len(code) <= 64
            and all(char in "0123456789abcdef" for char in code)
        ):
            raise ValueError("short_url must end in a lowercase hexadecimal code")

        return self._code_to_url[code]
```

<details><summary>Test results</summary>

```text
PASS  [functional]  test_round_trip_and_default_base
PASS  [functional]  test_custom_base_and_trailing_slashes
PASS  [functional]  test_duplicate_target_keeps_its_code
PASS  [functional]  test_collision_extends_digest_and_preserves_both_urls
PASS  [functional]  test_code_length_boundaries
PASS  [functional]  test_invalid_code_lengths
PASS  [functional]  test_invalid_base_urls
PASS  [functional]  test_invalid_target_urls
PASS  [functional]  test_empty_and_malformed_short_urls
PASS  [functional]  test_unknown_code_and_instance_isolation
PASS  [functional]  test_distinct_urls_preserved_without_normalization
```
</details>

<details><summary>Tests (tests/test_app.py)</summary>

```python
import hashlib

import pytest

from app import URLShortener


@pytest.mark.functional
def test_round_trip_and_default_base():
    shortener = URLShortener()
    target = "https://example.org/docs?q=1#part"
    short = shortener.shorten(target)
    digest = hashlib.sha256(target.encode("utf-8")).hexdigest()
    assert short == f"https://sho.rt/{digest[:6]}"
    assert shortener.resolve(short) == target


@pytest.mark.functional
def test_custom_base_and_trailing_slashes():
    shortener = URLShortener("http://s.example/path///", 4)
    short = shortener.shorten("http://example.org/")
    assert short.startswith("http://s.example/path/")
    assert not short.startswith("http://s.example/path//")
    assert shortener.resolve(short) == "http://example.org/"


@pytest.mark.functional
def test_duplicate_target_keeps_its_code():
    shortener = URLShortener(code_length=2)
    target = "https://example.org/a"
    first = shortener.shorten(target)
    assert shortener.shorten(target) == first
    assert shortener.resolve(first) == target


@pytest.mark.functional
def test_collision_extends_digest_and_preserves_both_urls():
    shortener = URLShortener(code_length=1)
    seen = {}
    for number in range(100):
        target = f"https://example.org/item/{number}"
        digest = hashlib.sha256(target.encode("utf-8")).hexdigest()
        if digest[0] in seen:
            first_target = seen[digest[0]]
            break
        seen[digest[0]] = target

    first_short = shortener.shorten(first_target)
    second_short = shortener.shorten(target)
    assert first_short.endswith("/" + digest[0])
    assert second_short.endswith("/" + digest[:2]) or len(second_short.rsplit("/", 1)[1]) > 2
    assert second_short != first_short
    assert shortener.resolve(first_short) == first_target
    assert shortener.resolve(second_short) == target
    assert shortener.shorten(first_target) == first_short


@pytest.mark.functional
def test_code_length_boundaries():
    target = "https://example.org/"
    for length in (1, 64):
        shortener = URLShortener(code_length=length)
        code = shortener.shorten(target).rsplit("/", 1)[1]
        assert len(code) == length
        assert shortener.resolve("https://sho.rt/" + code) == target


@pytest.mark.functional
def test_invalid_code_lengths():
    for value in (0, -1, 65):
        with pytest.raises(ValueError):
            URLShortener(code_length=value)
    for value in (True, 2.5, "6", None):
        with pytest.raises(TypeError):
            URLShortener(code_length=value)


@pytest.mark.functional
def test_invalid_base_urls():
    for value in (
        "",
        "example.org",
        "ftp://example.org",
        "https://",
        "https://u:p@example.org",
        "https://example.org?q=1",
        "https://example.org#part",
        "https://exa mple.org",
    ):
        with pytest.raises(ValueError):
            URLShortener(base_url=value)
    with pytest.raises(TypeError):
        URLShortener(base_url=None)


@pytest.mark.functional
def test_invalid_target_urls():
    shortener = URLShortener()
    for value in ("", "/relative", "ftp://example.org", "https://", "https://example.org/a b"):
        with pytest.raises(ValueError):
            shortener.shorten(value)
    for value in (None, 42):
        with pytest.raises(TypeError):
            shortener.shorten(value)


@pytest.mark.functional
def test_empty_and_malformed_short_urls():
    shortener = URLShortener(code_length=2)
    for value in ("", "ab", "https://other.example/ab", "https://sho.rt/", "https://sho.rt/a",
                  "https://sho.rt/AB", "https://sho.rt/gg", "https://sho.rt/ab/"):
        with pytest.raises(ValueError):
            shortener.resolve(value)
    with pytest.raises(TypeError):
        shortener.resolve(None)


@pytest.mark.functional
def test_unknown_code_and_instance_isolation():
    first = URLShortener(code_length=2)
    second = URLShortener(code_length=2)
    short = first.shorten("https://example.org/a")
    with pytest.raises(KeyError):
        second.resolve(short)
    with pytest.raises(KeyError):
        first.resolve("https://sho.rt/" + "f" * 64)


@pytest.mark.functional
def test_distinct_urls_preserved_without_normalization():
    shortener = URLShortener()
    a = "https://example.org/path"
    b = "https://example.org/path/"
    short_a = shortener.shorten(a)
    short_b = shortener.shorten(b)
    assert short_a != short_b
    assert shortener.resolve(short_a) == a
    assert shortener.resolve(short_b) == b
```
</details>

### `gen:gen-lib-a-url-shortener-with-collision-h-40100001:413371818e`

- Source: `data/work/b4-gpilot/general_rows.jsonl` line 4, line sha256 `cd949758cf016c33`
- Task pack: `data/tasks/general/gen-lib-a-url-shortener-with-collision-h-40100001`, prompt tier: blind, solver: openai:gpt-6-sol
- Rules checked: none (general code)
- Re-run now: **11/11 tests pass**

**Prompt (as the model sees it)**

```text
Implement a plain-Python URL shortener in app.py with a class named URLShortener. Its signatures are URLShortener(base_url: str = "https://sho.rt", code_length: int = 6) -> None, shorten(url: str) -> str, and resolve(short_url: str) -> str. Each instance keeps its own mappings in memory. A shortened URL is base_url with trailing slashes removed, followed by "/" and a lowercase hexadecimal code. For a new target URL, compute its SHA-256 hexadecimal digest from its UTF-8 bytes and try the first code_length characters. If that code belongs to a different target URL, try successively longer prefixes of the same digest until an unused code is found. If even the full digest is occupied, raise RuntimeError. Shortening the same URL again must return its original short URL, even if subsequent collisions occurred. Preserve target URLs exactly as supplied. base_url must be a string containing an absolute HTTP or HTTPS URL with a hostname, no credentials, query, fragment, or whitespace; invalid strings raise ValueError and non-strings raise TypeError. code_length must be an integer from 1 through 64, excluding bool: wrong types raise TypeError and out-of-range values raise ValueError. A target url must be a string containing an absolute HTTP or HTTPS URL with a hostname and no whitespace; invalid strings raise ValueError and non-strings raise TypeError. resolve accepts a full short URL, not a bare code. Non-string input raises TypeError. Input not matching this instance's normalized base_url plus "/" and a single lowercase hexadecimal code of length code_length through 64 raises ValueError. A well-formed short URL that has not been created by this instance raises KeyError.

Return the complete contents of app.py in a single ```python code block.
```

**Answer (training target)**

```python
import hashlib
import re
from urllib.parse import urlsplit


def _validate_url(url: str, *, is_base: bool) -> None:
    if not isinstance(url, str):
        raise TypeError("URL must be a string")
    if any(character.isspace() for character in url):
        raise ValueError("URL must not contain whitespace")

    try:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("URL must be an absolute HTTP or HTTPS URL with a hostname")
        # Accessing port also detects malformed port numbers.
        _ = parts.port
    except ValueError as exc:
        raise ValueError("Invalid URL") from exc

    if is_base:
        if parts.username is not None or parts.password is not None:
            raise ValueError("Base URL must not contain credentials")
        if "?" in url or "#" in url:
            raise ValueError("Base URL must not contain a query or fragment")


class URLShortener:
    def __init__(
        self, base_url: str = "https://sho.rt", code_length: int = 6
    ) -> None:
        _validate_url(base_url, is_base=True)
        if isinstance(code_length, bool) or not isinstance(code_length, int):
            raise TypeError("code_length must be an integer")
        if not 1 <= code_length <= 64:
            raise ValueError("code_length must be between 1 and 64")

        self.base_url = base_url.rstrip("/")
        self.code_length = code_length
        self._url_to_code: dict[str, str] = {}
        self._code_to_url: dict[str, str] = {}
        self._short_url_pattern = re.compile(
            re.escape(self.base_url)
            + rf"/[0-9a-f]{{{code_length},64}}"
        )

    def shorten(self, url: str) -> str:
        _validate_url(url, is_base=False)

        if url in self._url_to_code:
            return f"{self.base_url}/{self._url_to_code[url]}"

        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()
        for length in range(self.code_length, 65):
            code = digest[:length]
            if code not in self._code_to_url:
                self._code_to_url[code] = url
                self._url_to_code[url] = code
                return f"{self.base_url}/{code}"

        raise RuntimeError("No unused code is available for this URL")

    def resolve(self, short_url: str) -> str:
        if not isinstance(short_url, str):
            raise TypeError("short_url must be a string")
        if self._short_url_pattern.fullmatch(short_url) is None:
            raise ValueError("Invalid short URL")

        code = short_url[len(self.base_url) + 1 :]
        return self._code_to_url[code]
```

<details><summary>Test results</summary>

```text
PASS  [functional]  test_round_trip_and_default_base
PASS  [functional]  test_custom_base_and_trailing_slashes
PASS  [functional]  test_duplicate_target_keeps_its_code
PASS  [functional]  test_collision_extends_digest_and_preserves_both_urls
PASS  [functional]  test_code_length_boundaries
PASS  [functional]  test_invalid_code_lengths
PASS  [functional]  test_invalid_base_urls
PASS  [functional]  test_invalid_target_urls
PASS  [functional]  test_empty_and_malformed_short_urls
PASS  [functional]  test_unknown_code_and_instance_isolation
PASS  [functional]  test_distinct_urls_preserved_without_normalization
```
</details>

<details><summary>Tests (tests/test_app.py)</summary>

```python
import hashlib

import pytest

from app import URLShortener


@pytest.mark.functional
def test_round_trip_and_default_base():
    shortener = URLShortener()
    target = "https://example.org/docs?q=1#part"
    short = shortener.shorten(target)
    digest = hashlib.sha256(target.encode("utf-8")).hexdigest()
    assert short == f"https://sho.rt/{digest[:6]}"
    assert shortener.resolve(short) == target


@pytest.mark.functional
def test_custom_base_and_trailing_slashes():
    shortener = URLShortener("http://s.example/path///", 4)
    short = shortener.shorten("http://example.org/")
    assert short.startswith("http://s.example/path/")
    assert not short.startswith("http://s.example/path//")
    assert shortener.resolve(short) == "http://example.org/"


@pytest.mark.functional
def test_duplicate_target_keeps_its_code():
    shortener = URLShortener(code_length=2)
    target = "https://example.org/a"
    first = shortener.shorten(target)
    assert shortener.shorten(target) == first
    assert shortener.resolve(first) == target


@pytest.mark.functional
def test_collision_extends_digest_and_preserves_both_urls():
    shortener = URLShortener(code_length=1)
    seen = {}
    for number in range(100):
        target = f"https://example.org/item/{number}"
        digest = hashlib.sha256(target.encode("utf-8")).hexdigest()
        if digest[0] in seen:
            first_target = seen[digest[0]]
            break
        seen[digest[0]] = target

    first_short = shortener.shorten(first_target)
    second_short = shortener.shorten(target)
    assert first_short.endswith("/" + digest[0])
    assert second_short.endswith("/" + digest[:2]) or len(second_short.rsplit("/", 1)[1]) > 2
    assert second_short != first_short
    assert shortener.resolve(first_short) == first_target
    assert shortener.resolve(second_short) == target
    assert shortener.shorten(first_target) == first_short


@pytest.mark.functional
def test_code_length_boundaries():
    target = "https://example.org/"
    for length in (1, 64):
        shortener = URLShortener(code_length=length)
        code = shortener.shorten(target).rsplit("/", 1)[1]
        assert len(code) == length
        assert shortener.resolve("https://sho.rt/" + code) == target


@pytest.mark.functional
def test_invalid_code_lengths():
    for value in (0, -1, 65):
        with pytest.raises(ValueError):
            URLShortener(code_length=value)
    for value in (True, 2.5, "6", None):
        with pytest.raises(TypeError):
            URLShortener(code_length=value)


@pytest.mark.functional
def test_invalid_base_urls():
    for value in (
        "",
        "example.org",
        "ftp://example.org",
        "https://",
        "https://u:p@example.org",
        "https://example.org?q=1",
        "https://example.org#part",
        "https://exa mple.org",
    ):
        with pytest.raises(ValueError):
            URLShortener(base_url=value)
    with pytest.raises(TypeError):
        URLShortener(base_url=None)


@pytest.mark.functional
def test_invalid_target_urls():
    shortener = URLShortener()
    for value in ("", "/relative", "ftp://example.org", "https://", "https://example.org/a b"):
        with pytest.raises(ValueError):
            shortener.shorten(value)
    for value in (None, 42):
        with pytest.raises(TypeError):
            shortener.shorten(value)


@pytest.mark.functional
def test_empty_and_malformed_short_urls():
    shortener = URLShortener(code_length=2)
    for value in ("", "ab", "https://other.example/ab", "https://sho.rt/", "https://sho.rt/a",
                  "https://sho.rt/AB", "https://sho.rt/gg", "https://sho.rt/ab/"):
        with pytest.raises(ValueError):
            shortener.resolve(value)
    with pytest.raises(TypeError):
        shortener.resolve(None)


@pytest.mark.functional
def test_unknown_code_and_instance_isolation():
    first = URLShortener(code_length=2)
    second = URLShortener(code_length=2)
    short = first.shorten("https://example.org/a")
    with pytest.raises(KeyError):
        second.resolve(short)
    with pytest.raises(KeyError):
        first.resolve("https://sho.rt/" + "f" * 64)


@pytest.mark.functional
def test_distinct_urls_preserved_without_normalization():
    shortener = URLShortener()
    a = "https://example.org/path"
    b = "https://example.org/path/"
    short_a = shortener.shorten(a)
    short_b = shortener.shorten(b)
    assert short_a != short_b
    assert shortener.resolve(short_a) == a
    assert shortener.resolve(short_b) == b
```
</details>

### `gen:gen-api-an-interval-scheduler-for-meetin-40100000:81af55ae79`

- Source: `data/work/b4-gpilot/general_rows.jsonl` line 2, line sha256 `1a268c665809a621`
- Task pack: `data/tasks/general/gen-api-an-interval-scheduler-for-meetin-40100000`, prompt tier: blind, solver: openai:gpt-6-sol
- Rules checked: none (general code)
- Re-run now: **11/11 tests pass**

**Prompt (as the model sees it)**

```text
Build a single-file FastAPI interval scheduler in `app.py` that exposes `app` and keeps rooms and reservations in memory. Intervals use integer minutes from midnight and are half-open: `[start, end)`. Room codes are trimmed before storage, must be nonempty, and are case-sensitive. IDs are positive integers assigned by the app. For all routes, missing or ill-typed JSON input returns 422 with `{"error":"invalid input"}`; an unknown ID returns 404 with `{"error":"not found"}`.
- `POST /rooms` — JSON input: `code` (string), `size` (string: `small` or `large`). Return 200 with `{"id": integer}`. An unsupported string size returns 422 with `{"error":"invalid size"}`; an empty code after trimming returns 422 with `{"error":"invalid code"}`; a duplicate trimmed code returns 409 with `{"error":"duplicate code"}`.
- `GET /rooms` — No JSON input. Return 200 with `{"rooms":[{"id": integer, "code": string, "size": string}, ...]}`, ordered by ID.
- `POST /reservations` — JSON input: `room_id` (integer), `start` (integer), `end` (integer). Return 200 with `{"id": integer}`. Require `0 <= start < end <= 1440`; otherwise return 422 with `{"error":"invalid interval"}`. An unknown room returns 404. An interval overlapping an existing reservation in the same room returns 409 with `{"error":"overlap"}`; touching endpoints do not overlap.
- `GET /rooms/{room_id}/reservations` — No JSON input. Return 200 with `{"reservations":[{"id": integer, "room_id": integer, "start": integer, "end": integer}, ...]}`, ordered by start and then ID. An unknown room returns 404.
- `DELETE /reservations/{reservation_id}` — No JSON input. Delete the reservation and return 204 with an empty body. An unknown reservation returns 404.

Return the complete contents of app.py in a single ```python code block.
```

**Answer (training target)**

```python
from itertools import count

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, StrictInt, StrictStr

app = FastAPI()

rooms: dict[int, dict] = {}
room_codes: set[str] = set()
reservations: dict[int, dict] = {}
room_ids = count(1)
reservation_ids = count(1)


class RoomInput(BaseModel):
    code: StrictStr
    size: StrictStr


class ReservationInput(BaseModel):
    room_id: StrictInt
    start: StrictInt
    end: StrictInt


@app.exception_handler(RequestValidationError)
async def invalid_input_handler(request, exc):
    return JSONResponse(status_code=422, content={"error": "invalid input"})


def error(status_code: int, message: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"error": message})


@app.post("/rooms")
def create_room(data: RoomInput):
    if data.size not in {"small", "large"}:
        return error(422, "invalid size")

    code = data.code.strip()
    if not code:
        return error(422, "invalid code")
    if code in room_codes:
        return error(409, "duplicate code")

    room_id = next(room_ids)
    rooms[room_id] = {"id": room_id, "code": code, "size": data.size}
    room_codes.add(code)
    return {"id": room_id}


@app.get("/rooms")
def list_rooms():
    return {"rooms": [rooms[room_id] for room_id in sorted(rooms)]}


@app.post("/reservations")
def create_reservation(data: ReservationInput):
    if not 0 <= data.start < data.end <= 1440:
        return error(422, "invalid interval")
    if data.room_id not in rooms:
        return error(404, "not found")

    for existing in reservations.values():
        if (
            existing["room_id"] == data.room_id
            and data.start < existing["end"]
            and existing["start"] < data.end
        ):
            return error(409, "overlap")

    reservation_id = next(reservation_ids)
    reservations[reservation_id] = {
        "id": reservation_id,
        "room_id": data.room_id,
        "start": data.start,
        "end": data.end,
    }
    return {"id": reservation_id}


@app.get("/rooms/{room_id}/reservations")
def list_reservations(room_id: int):
    if room_id not in rooms:
        return error(404, "not found")

    matching = [
        reservation
        for reservation in reservations.values()
        if reservation["room_id"] == room_id
    ]
    matching.sort(key=lambda reservation: (reservation["start"], reservation["id"]))
    return {"reservations": matching}


@app.delete("/reservations/{reservation_id}")
def delete_reservation(reservation_id: int):
    if reservation_id not in reservations:
        return error(404, "not found")

    del reservations[reservation_id]
    return Response(status_code=204)
```

<details><summary>Test results</summary>

```text
PASS  [functional]  test_create_and_list_room
PASS  [functional]  test_duplicate_trimmed_code
PASS  [functional]  test_invalid_room_values
PASS  [functional]  test_create_and_list_reservations_sorted
PASS  [functional]  test_empty_reservations_and_boundary_minutes
PASS  [functional]  test_overlaps_including_duplicate_interval
PASS  [functional]  test_same_interval_in_different_rooms
PASS  [functional]  test_invalid_intervals
PASS  [functional]  test_missing_and_ill_typed_reservation_fields
PASS  [functional]  test_unknown_ids
PASS  [functional]  test_delete_frees_interval
```
</details>

<details><summary>Tests (tests/test_app.py)</summary>

```python
import uuid

import pytest
from fastapi.testclient import TestClient

from app import app


def code():
    return "room-" + uuid.uuid4().hex


def room(client, size="small"):
    response = client.post("/rooms", json={"code": code(), "size": size})
    assert response.status_code == 200
    return response.json()["id"]


@pytest.mark.functional
def test_create_and_list_room():
    client = TestClient(app)
    label = code()
    response = client.post("/rooms", json={"code": f"  {label}  ", "size": "large"})
    assert response.status_code == 200
    room_id = response.json()["id"]
    assert isinstance(room_id, int)
    listing = client.get("/rooms")
    assert listing.status_code == 200
    rooms = listing.json()["rooms"]
    assert rooms == sorted(rooms, key=lambda item: item["id"])
    assert {"id": room_id, "code": label, "size": "large"} in rooms


@pytest.mark.functional
def test_duplicate_trimmed_code():
    client = TestClient(app)
    label = code()
    assert client.post("/rooms", json={"code": label, "size": "small"}).status_code == 200
    response = client.post("/rooms", json={"code": f" {label} ", "size": "large"})
    assert response.status_code == 409
    assert response.json() == {"error": "duplicate code"}


@pytest.mark.functional
def test_invalid_room_values():
    client = TestClient(app)
    for payload, status, error in [
        ({"code": "   ", "size": "small"}, 422, "invalid code"),
        ({"code": code(), "size": "medium"}, 422, "invalid size"),
        ({"code": code(), "size": 4}, 422, "invalid input"),
        ({"size": "small"}, 422, "invalid input"),
        ({}, 422, "invalid input"),
    ]:
        response = client.post("/rooms", json=payload)
        assert response.status_code == status
        assert response.json() == {"error": error}


@pytest.mark.functional
def test_create_and_list_reservations_sorted():
    client = TestClient(app)
    room_id = room(client)
    later = client.post(
        "/reservations", json={"room_id": room_id, "start": 600, "end": 700}
    )
    earlier = client.post(
        "/reservations", json={"room_id": room_id, "start": 100, "end": 200}
    )
    assert later.status_code == earlier.status_code == 200
    listing = client.get(f"/rooms/{room_id}/reservations")
    assert listing.status_code == 200
    assert listing.json() == {
        "reservations": [
            {"id": earlier.json()["id"], "room_id": room_id, "start": 100, "end": 200},
            {"id": later.json()["id"], "room_id": room_id, "start": 600, "end": 700},
        ]
    }


@pytest.mark.functional
def test_empty_reservations_and_boundary_minutes():
    client = TestClient(app)
    room_id = room(client)
    assert client.get(f"/rooms/{room_id}/reservations").json() == {"reservations": []}
    first = client.post(
        "/reservations", json={"room_id": room_id, "start": 0, "end": 720}
    )
    second = client.post(
        "/reservations", json={"room_id": room_id, "start": 720, "end": 1440}
    )
    assert first.status_code == second.status_code == 200


@pytest.mark.functional
def test_overlaps_including_duplicate_interval():
    client = TestClient(app)
    room_id = room(client)
    payload = {"room_id": room_id, "start": 100, "end": 200}
    assert client.post("/reservations", json=payload).status_code == 200
    for start, end in [(100, 200), (50, 101), (199, 250), (120, 130)]:
        response = client.post(
            "/reservations", json={"room_id": room_id, "start": start, "end": end}
        )
        assert response.status_code == 409
        assert response.json() == {"error": "overlap"}


@pytest.mark.functional
def test_same_interval_in_different_rooms():
    client = TestClient(app)
    first, second = room(client), room(client)
    for room_id in (first, second):
        response = client.post(
            "/reservations", json={"room_id": room_id, "start": 10, "end": 20}
        )
        assert response.status_code == 200


@pytest.mark.functional
def test_invalid_intervals():
    client = TestClient(app)
    room_id = room(client)
    for start, end in [(-1, 10), (10, 10), (20, 10), (0, 1441), (1440, 1440)]:
        response = client.post(
            "/reservations", json={"room_id": room_id, "start": start, "end": end}
        )
        assert response.status_code == 422
        assert response.json() == {"error": "invalid interval"}


@pytest.mark.functional
def test_missing_and_ill_typed_reservation_fields():
    client = TestClient(app)
    room_id = room(client)
    for payload in [
        {},
        {"room_id": room_id, "start": 0},
        {"room_id": room_id, "start": True, "end": 10},
        {"room_id": str(room_id), "start": 0, "end": 10},
        {"room_id": room_id, "start": 0.5, "end": 10},
    ]:
        response = client.post("/reservations", json=payload)
        assert response.status_code == 422
        assert response.json() == {"error": "invalid input"}


@pytest.mark.functional
def test_unknown_ids():
    client = TestClient(app)
    unknown = 10**12
    response = client.post(
        "/reservations", json={"room_id": unknown, "start": 0, "end": 1}
    )
    assert response.status_code == 404
    assert response.json() == {"error": "not found"}
    for method, path in [
        (client.get, f"/rooms/{unknown}/reservations"),
        (client.delete, f"/reservations/{unknown}"),
    ]:
        response = method(path)
        assert response.status_code == 404
        assert response.json() == {"error": "not found"}


@pytest.mark.functional
def test_delete_frees_interval():
    client = TestClient(app)
    room_id = room(client)
    payload = {"room_id": room_id, "start": 300, "end": 400}
    created = client.post("/reservations", json=payload)
    reservation_id = created.json()["id"]
    deleted = client.delete(f"/reservations/{reservation_id}")
    assert deleted.status_code == 204
    assert deleted.content == b""
    assert client.get(f"/rooms/{room_id}/reservations").json() == {"reservations": []}
    assert client.post("/reservations", json=payload).status_code == 200
    missing = client.delete(f"/reservations/{reservation_id}")
    assert missing.status_code == 404
    assert missing.json() == {"error": "not found"}
```
</details>
