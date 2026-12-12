import logging

from fastapi import Body, FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
records = {}
parts = {}
next_request = 1
next_part = 1


@app.exception_handler(RequestValidationError)
async def bad_request_validation(request, exc):
    return JSONResponse(status_code=400, content={"detail": "invalid input"})


def fail(code, message):
    raise HTTPException(status_code=code, detail=message)


def owner(header):
    if not header:
        fail(400, "missing user header")
    return header


def string_fields(data, required, optional, booleans=()):
    if not isinstance(data, dict) or not set(required) <= data.keys():
        fail(400, "invalid input")
    if set(data) - set(required) - set(optional) - set(booleans):
        fail(400, "invalid input")
    if any(
        type(data[k]) is not str
        for k in set(required) | (set(optional) & data.keys())
    ):
        fail(400, "invalid input")
    if any(type(data[k]) is not bool for k in set(booleans) & data.keys()):
        fail(400, "invalid input")


def get_record(rid, user):
    owner(user)
    record = records.get(rid)
    if record is None or record["owner"] != user:
        fail(404, "request not found")
    return record


def public(record):
    return {
        k: record[k]
        for k in ("id", "name", "dob", "expedited", "note", "status")
    }


@app.post("/requests", status_code=201)
def create(body: dict = Body(...), x_user_id: str | None = Header(None)):
    global next_request
    owner(x_user_id)
    string_fields(body, ("name", "dob"), ("note",), ("expedited",))
    rid = next_request
    next_request += 1
    records[rid] = {
        "id": rid,
        "owner": x_user_id,
        "name": body["name"],
        "dob": body["dob"],
        "expedited": body.get("expedited", False),
        "note": body.get("note", ""),
        "status": "open",
    }
    log.info("request created id=%s", rid)
    return {"id": rid}


@app.get("/requests/{rid}")
def detail(rid: int, x_user_id: str | None = Header(None)):
    return public(get_record(rid, x_user_id))


@app.get("/requests/{rid}/summary")
def summary(rid: int, x_user_id: str | None = Header(None)):
    record = get_record(rid, x_user_id)
    return {k: record[k] for k in ("id", "name", "status")}


@app.patch("/requests/{rid}")
def update(
    rid: int, body: dict = Body(...), x_user_id: str | None = Header(None)
):
    record = get_record(rid, x_user_id)
    string_fields(body, (), ("name", "dob", "note", "status"), ("expedited",))
    if "status" in body and body["status"] not in ("open", "closed"):
        fail(422, "invalid status")
    if record["status"] == "closed":
        fail(
            409,
            f"request is closed: {record['name']}, {record['dob']}, {record['note']}",
        )
    record.update(body)
    log.info("request updated id=%s", rid)
    return public(record)


@app.post("/requests/{rid}/parts", status_code=201)
def add_parts(
    rid: int, body: dict = Body(...), x_user_id: str | None = Header(None)
):
    global next_part
    record = get_record(rid, x_user_id)
    if record["status"] == "closed":
        fail(409, "request is closed")
    if set(body) != {"prescriber", "items"} or type(body["prescriber"]) is not str:
        fail(400, "invalid input")
    items = body["items"]
    if type(items) is not list or not items:
        fail(400, "invalid input")
    for item in items:
        if (
            type(item) is not dict
            or set(item) != {"drug", "quantity"}
            or type(item["drug"]) is not str
            or type(item["quantity"]) is not int
            or item["quantity"] <= 0
        ):
            fail(400, "invalid input")
    pid = next_part
    next_part += 1
    parts[pid] = {
        "id": pid,
        "request_id": rid,
        "prescriber": body["prescriber"],
        "items": [item.copy() for item in items],
    }
    log.info("parts request created id=%s", pid)
    return {
        "id": pid,
        "request_id": rid,
        "total": sum(item["quantity"] for item in items),
    }
