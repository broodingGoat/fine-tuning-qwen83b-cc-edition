import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


app = FastAPI()
app.state.records = {}
app.state.bookings = {}
app.state.next_application = 1
app.state.next_booking = 1
log = logging.getLogger("app")

TEXT_FIELDS = ("applicant_name",)
LIST_FIELDS = ("prior_addresses", "preferred_neighborhoods")


def fail(code, text):
    return JSONResponse({"error": text}, status_code=code)


async def object_body(request):
    try:
        value = await request.json()
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def valid_fields(body, required=()):
    if body is None or any(field not in body for field in required):
        return False
    for field in TEXT_FIELDS:
        if field in body and not isinstance(body[field], str):
            return False
    if "annual_income" in body and type(body["annual_income"]) is not int:
        return False
    for field in LIST_FIELDS:
        if field in body and (
            not isinstance(body[field], list)
            or any(not isinstance(item, str) for item in body[field])
        ):
            return False
    if "accepts_updates" in body and type(body["accepts_updates"]) is not bool:
        return False
    return True


def identity(request):
    return request.headers.get("X-User-Id") or None


def lookup(number, user):
    item = app.state.records.get(number)
    if item is None or item["owner_id"] != user:
        return None
    return item


@app.post("/applications")
async def create(request: Request):
    user = identity(request)
    if user is None:
        return fail(400, "invalid request")
    body = await object_body(request)
    if not valid_fields(body, ("applicant_name", "annual_income", "prior_addresses")):
        return fail(400, "invalid application")
    number = app.state.next_application
    app.state.next_application += 1
    record = {
        "id": number,
        "owner_id": user,
        "applicant_name": body["applicant_name"],
        "annual_income": body["annual_income"],
        "prior_addresses": list(body["prior_addresses"]),
        "preferred_neighborhoods": list(body.get("preferred_neighborhoods", [])),
        "accepts_updates": body.get("accepts_updates", True),
        "status": "draft",
    }
    app.state.records[number] = record
    log.info("created application %s", number)
    return {"id": number}


@app.get("/applications/{application_id}")
async def detail(application_id: int, request: Request):
    user = identity(request)
    if user is None:
        return fail(400, "invalid request")
    record = lookup(application_id, user)
    if record is None:
        return fail(404, "application not found")
    log.info("viewed application %s", application_id)
    return dict(record)


@app.patch("/applications/{application_id}")
async def update(application_id: int, request: Request):
    user = identity(request)
    if user is None:
        return fail(400, "invalid request")
    record = lookup(application_id, user)
    if record is None:
        return fail(404, "application not found")
    body = await object_body(request)
    if body is None:
        return fail(400, "invalid application")
    if "status" in body and isinstance(body["status"], str):
        if body["status"] not in ("draft", "submitted"):
            return fail(422, "invalid status")
    if not valid_fields(body) or ("status" in body and not isinstance(body["status"], str)):
        return fail(400, "invalid application")
    if record["status"] == "submitted":
        return fail(400, f"Application for {record['applicant_name']} cannot be changed")
    changes = {
        key: value for key, value in body.items()
        if key in (
            "applicant_name", "annual_income", "prior_addresses",
            "preferred_neighborhoods", "accepts_updates", "status",
        )
    }
    record.update(changes)
    log.info("updated application %s", application_id)
    return dict(record)


@app.post("/applications/{application_id}/viewing-bookings")
async def book(application_id: int, request: Request):
    user = identity(request)
    if user is None:
        return fail(400, "invalid request")
    if lookup(application_id, user) is None:
        return fail(404, "application not found")
    body = await object_body(request)
    if body is None or not isinstance(body.get("slots"), list):
        return fail(400, "invalid booking")
    slots = body["slots"]
    for slot in slots:
        if not isinstance(slot, dict):
            return fail(400, "invalid booking")
        if not isinstance(slot.get("slot_code"), str):
            return fail(400, "invalid booking")
        if type(slot.get("seats")) is not int or slot["seats"] <= 0:
            return fail(400, "invalid booking")
    number = app.state.next_booking
    app.state.next_booking += 1
    total = sum(slot["seats"] for slot in slots)
    app.state.bookings[number] = {
        "id": number, "application_id": application_id,
        "slots": slots, "total_seats": total,
    }
    log.info("created viewing booking %s", number)
    return {"id": number, "application_id": application_id, "total_seats": total}


@app.get("/admin/applications")
async def admin_list():
    summaries = []
    for record in app.state.records.values():
        summaries.append({
            "id": record["id"],
            "applicant_name": record["applicant_name"],
            "status": record["status"],
        })
    return {"applications": summaries}
