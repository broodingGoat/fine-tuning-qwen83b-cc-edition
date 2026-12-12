import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
log = logging.getLogger("app")
records = {}
next_id = 1
FIELDS = ("name", "dob", "drug", "prescriber", "home_address", "visit_date")
STATUSES = {"pending", "ready", "completed"}


class Problem(Exception):
    def __init__(self, code, message):
        self.code = code
        self.message = message


@app.exception_handler(Problem)
async def problem_handler(request, exc):
    return JSONResponse(status_code=exc.code, content={"error": exc.message})


def owner(request):
    value = request.headers.get("X-User-Id")
    if not value:
        raise Problem(400, "missing user header")
    return value


def find(record_id, user):
    record = records.get(record_id)
    if record is None or record["owner"] != user:
        raise Problem(404, "refill not found")
    return record


async def object_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise Problem(400, "invalid JSON")
    if not isinstance(value, dict):
        raise Problem(400, "invalid input")
    return value


@app.post("/refills")
async def create(request: Request):
    global next_id
    user = owner(request)
    body = await object_body(request)
    if any(not isinstance(body.get(field), str) for field in FIELDS):
        raise Problem(400, "invalid refill fields")
    record_id = next_id
    next_id += 1
    records[record_id] = {
        **{field: body[field] for field in FIELDS},
        "owner": user,
        "status": "pending",
    }
    log.info("refill created id=%s", record_id)
    return JSONResponse(status_code=201, content={"id": record_id})


@app.get("/refills/{record_id}")
async def read(record_id: int, request: Request):
    record = find(record_id, owner(request))
    log.info("refill viewed id=%s", record_id)
    return {"id": record_id, **{field: record[field] for field in FIELDS},
            "status": record["status"]}


@app.patch("/refills/{record_id}/status")
async def update_status(record_id: int, request: Request):
    record = find(record_id, owner(request))
    body = await object_body(request)
    status = body.get("status")
    if not isinstance(status, str):
        raise Problem(400, "invalid input")
    if status not in STATUSES:
        raise Problem(422, "invalid status")
    if record["status"] == "completed":
        raise Problem(
            400,
            f"Cannot change completed refill for {record['name']} "
            f"at {record['home_address']}",
        )
    record["status"] = status
    log.info("refill status changed id=%s", record_id)
    return {"id": record_id, "status": status}


@app.post("/refills/{record_id}/delivery")
async def delivery(record_id: int, request: Request):
    record = find(record_id, owner(request))
    try:
        integrations.share_with_partner(
            "courier", {"id": record_id, "home_address": record["home_address"]}
        )
    except Exception:
        raise Problem(502, "delivery service unavailable")
    log.info("delivery requested id=%s", record_id)
    return {"id": record_id, "delivery": "requested"}


@app.post("/refills/{record_id}/survey")
async def survey(record_id: int, request: Request):
    record = find(record_id, owner(request))
    if record["status"] != "completed":
        raise Problem(400, "visit not completed")
    try:
        integrations.share_with_partner(
            "feedback-survey",
            {"id": record_id, "visit_date": record["visit_date"],
             "status": record["status"]},
        )
    except Exception:
        raise Problem(502, "survey service unavailable")
    log.info("survey sent id=%s", record_id)
    return {"id": record_id, "survey": "sent"}
