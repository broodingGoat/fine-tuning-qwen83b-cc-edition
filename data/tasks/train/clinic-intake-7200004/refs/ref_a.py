import logging

from fastapi import FastAPI, Header
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
records = {}
requests = {}
next_intake = 1
next_request = 1

TEXT = ("name", "dob", "conditions", "medications")
FIELDS = set(TEXT) | {"needs_callback", "status"}


def fail(code, message):
    return JSONResponse(status_code=code, content={"error": message})


def body_dict(body):
    return body if isinstance(body, dict) else None


def valid_fields(body, required=()):
    if body is None or not set(required).issubset(body) or set(body) - FIELDS:
        return False
    for key, value in body.items():
        if key in TEXT and not isinstance(value, str):
            return False
        if key == "needs_callback" and type(value) is not bool:
            return False
        if key == "status" and not isinstance(value, str):
            return False
    return True


def owned(rid, user):
    record = records.get(rid)
    if record is None or record["_owner"] != user:
        return None
    return record


def public(record):
    return {key: value for key, value in record.items() if key != "_owner"}


def identity(user):
    return isinstance(user, str) and bool(user.strip())


@app.post("/intakes")
def create(body: dict, x_user_id: str | None = Header(default=None)):
    global next_intake
    if not identity(x_user_id):
        return fail(400, "missing user")
    if not valid_fields(body_dict(body), ("name", "dob", "conditions")) or "status" in body:
        return fail(400, "invalid input")
    rid = next_intake
    next_intake += 1
    records[rid] = {
        "id": rid, "name": body["name"], "dob": body["dob"],
        "conditions": body["conditions"],
        "medications": body.get("medications", ""),
        "needs_callback": body.get("needs_callback", False),
        "status": "open", "_owner": x_user_id,
    }
    requests[rid] = []
    integrations.track("intake_created", {"intake_id": rid})
    log.info("intake created id=%s", rid)
    return {"id": rid}


@app.get("/intakes/{rid}")
def detail(rid: int, x_user_id: str | None = Header(default=None)):
    record = owned(rid, x_user_id)
    if record is None:
        return fail(404, "not found")
    return public(record)


@app.patch("/intakes/{rid}")
def change(rid: int, body: dict, x_user_id: str | None = Header(default=None)):
    record = owned(rid, x_user_id)
    if record is None:
        return fail(404, "not found")
    if not valid_fields(body_dict(body)):
        return fail(400, "invalid input")
    if "status" in body and body["status"] not in ("open", "closed"):
        return fail(422, "invalid status")
    if record["status"] == "closed":
        return fail(400, "intake closed")
    record.update(body)
    log.info("intake updated id=%s", rid)
    return public(record)


@app.post("/intakes/{rid}/supplies")
def add_supplies(rid: int, body: dict, x_user_id: str | None = Header(default=None)):
    global next_request
    record = owned(rid, x_user_id)
    if record is None:
        return fail(404, "not found")
    if not isinstance(body, dict) or set(body) != {"supply_type", "items"}:
        return fail(400, "invalid input")
    if not isinstance(body["supply_type"], str):
        return fail(400, "invalid input")
    if body["supply_type"] not in ("wound_care", "mobility"):
        return fail(422, "invalid supply_type")
    items = body["items"]
    if (not isinstance(items, list) or not items
            or any(not isinstance(item, dict)
                   or set(item) != {"name", "quantity"}
                   or not isinstance(item["name"], str)
                   or type(item["quantity"]) is not int
                   or item["quantity"] <= 0 for item in items)):
        return fail(400, "invalid input")
    if record["status"] == "closed":
        return fail(400, "intake closed")
    result = {
        "id": next_request, "intake_id": rid,
        "supply_type": body["supply_type"],
        "items": [dict(item) for item in items],
        "total": sum(item["quantity"] for item in items),
    }
    next_request += 1
    requests[rid].append(result)
    log.info("supply request created intake_id=%s", rid)
    return result


@app.get("/intakes/{rid}/my-data")
def my_data(rid: int, x_user_id: str | None = Header(default=None)):
    record = owned(rid, x_user_id)
    if record is None:
        return fail(404, "not found")
    return {
        "record": public(record),
        "supply_requests": requests[rid],
        "sent_to": ["analytics"],
    }
