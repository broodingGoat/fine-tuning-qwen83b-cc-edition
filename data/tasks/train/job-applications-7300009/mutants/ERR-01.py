import itertools
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
applications = {}
owners = {}
parts_requests = {}
application_ids = itertools.count(1)
parts_ids = itertools.count(1)

FIELDS = {
    "name": str,
    "resume_text": str,
    "email": str,
    "remote_only": bool,
    "cover_letter": str,
    "stage": str,
}
DETAIL_FIELDS = ("id", *FIELDS)


def error(status, message):
    return JSONResponse(status_code=status, content={"detail": message})


def user(request):
    value = request.headers.get("X-User-Id")
    return value if value and value.strip() else None


async def body_dict(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def valid_application(data, creating=False):
    if data is None:
        return False, "invalid input"
    if creating and not {"name", "resume_text", "email"} <= data.keys():
        return False, "missing field"
    if any(key not in FIELDS for key in data):
        return False, "invalid input"
    for key, value in data.items():
        if type(value) is not FIELDS[key]:
            return False, "invalid input"
        if key == "name" and not value.strip():
            return False, "invalid name"
        if key == "stage" and value not in ("draft", "submitted"):
            return False, "invalid stage"
    return True, ""


def find(application_id, caller):
    record = applications.get(application_id)
    if record is None or owners.get(application_id) != caller:
        return None
    return record


def full(record):
    return {field: record[field] for field in DETAIL_FIELDS}


@app.post("/applications")
async def create_application(request: Request):
    caller = user(request)
    if caller is None:
        return error(422, "invalid user")
    data = await body_dict(request)
    valid, message = valid_application(data, creating=True)
    if not valid or "stage" in data:
        return error(422, message if not valid else "invalid input")
    application_id = next(application_ids)
    applications[str(application_id)] = {
        "id": application_id,
        "name": data["name"],
        "resume_text": data["resume_text"],
        "email": data["email"],
        "remote_only": data.get("remote_only", False),
        "cover_letter": data.get("cover_letter", ""),
        "stage": "draft",
    }
    owners[str(application_id)] = caller
    log.info("application created %s", application_id)
    return JSONResponse(status_code=201, content={"id": application_id})


@app.get("/applications")
async def list_applications(request: Request):
    caller = user(request)
    if caller is None:
        return error(422, "invalid user")
    rows = [
        {"id": record["id"], "name": record["name"], "stage": record["stage"]}
        for key, record in applications.items()
        if owners.get(key) == caller
    ]
    log.info("applications listed")
    return {"applications": rows}


@app.get("/applications/{application_id}")
async def get_application(application_id: str, request: Request):
    caller = user(request)
    if caller is None:
        return error(422, "invalid user")
    record = find(application_id, caller)
    if record is None:
        return error(404, "application not found")
    log.info("application viewed %s", record["id"])
    return full(record)


@app.patch("/applications/{application_id}")
async def patch_application(application_id: str, request: Request):
    caller = user(request)
    if caller is None:
        return error(422, "invalid user")
    record = find(application_id, caller)
    if record is None:
        return error(404, "application not found")
    data = await body_dict(request)
    valid, message = valid_application(data)
    if not valid:
        return error(422, message)
    record.update(data)
    log.info("application updated %s", record["id"])
    return full(record)


@app.post("/applications/{application_id}/parts-requests")
async def create_parts_request(application_id: str, request: Request):
    caller = user(request)
    if caller is None:
        return error(422, "invalid user")
    record = find(application_id, caller)
    if record is None:
        return error(404, "application not found")
    data = await body_dict(request)
    if data is None or set(data) != {"items", "urgency"}:
        return error(422, "invalid input")
    items = data["items"]
    urgency = data["urgency"]
    if not isinstance(urgency, str) or urgency not in ("standard", "rush"):
        return error(422, "invalid urgency")
    if not isinstance(items, list) or not items:
        return error(422, "invalid items")
    for item in items:
        if (
            not isinstance(item, dict)
            or set(item) != {"name", "quantity"}
            or type(item["name"]) is not str
            or not item["name"].strip()
            or type(item["quantity"]) is not int
            or item["quantity"] <= 0
        ):
            return error(422, "invalid item")
    if record["stage"] == "submitted":
        return error(400, f"application submitted: {record['resume_text']}")
    parts_id = next(parts_ids)
    result = {
        "id": parts_id,
        "application_id": record["id"],
        "urgency": urgency,
        "total_quantity": sum(item["quantity"] for item in items),
    }
    parts_requests[parts_id] = {"result": result, "items": items}
    log.info("parts request created %s", parts_id)
    return JSONResponse(status_code=201, content=result)
