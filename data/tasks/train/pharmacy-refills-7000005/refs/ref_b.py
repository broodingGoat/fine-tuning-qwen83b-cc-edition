import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")
refills = {}
children = []
sequence = {"refill": 0, "child": 0}
RATES = {"courier": 7, "packing": 3}
TEXT_FIELDS = ("name", "dob", "drug")
FIELDS = set(TEXT_FIELDS) | {"prescriber_names", "reminder_enabled", "status"}


def reply_error(status, message):
    return JSONResponse({"error": message}, status_code=status)


def new_id(kind):
    sequence[kind] += 1
    return sequence[kind]


async def json_dict(request):
    try:
        payload = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return payload if type(payload) is dict else None


def check_fields(payload, creation=False):
    if payload is None:
        return reply_error(400, "invalid input")
    permitted = FIELDS - {"status"} if creation else FIELDS
    if set(payload) - permitted:
        return reply_error(400, "invalid input")
    if creation and any(key not in payload for key in TEXT_FIELDS):
        return reply_error(400, "invalid input")
    for key in TEXT_FIELDS:
        if key in payload and type(payload[key]) is not str:
            return reply_error(400, "invalid input")
    if "prescriber_names" in payload:
        names = payload["prescriber_names"]
        if type(names) is not list or any(type(name) is not str for name in names):
            return reply_error(400, "invalid input")
    if "reminder_enabled" in payload and type(payload["reminder_enabled"]) is not bool:
        return reply_error(400, "invalid input")
    if "status" in payload:
        if type(payload["status"]) is not str:
            return reply_error(400, "invalid input")
        if payload["status"] not in ("pending", "approved"):
            return reply_error(422, "invalid status")
    return None


def get_refill(request, rid):
    user = request.headers.get("X-User-Id")
    if not user:
        return None, reply_error(400, "missing user header")
    found = refills.get(rid)
    if found is None or found["user_id"] != user:
        return None, reply_error(404, "refill not found")
    return found, None


@app.post("/refills")
async def register(request: Request):
    user = request.headers.get("X-User-Id")
    if not user:
        return reply_error(400, "missing user header")
    payload = await json_dict(request)
    issue = check_fields(payload, creation=True)
    if issue is not None:
        return issue

    saved = {
        "id": new_id("refill"),
        "user_id": user,
        "name": payload["name"],
        "dob": payload["dob"],
        "drug": payload["drug"],
        "prescriber_names": list(payload.get("prescriber_names", [])),
        "reminder_enabled": payload.get("reminder_enabled", True),
        "status": "pending",
    }
    refills[saved["id"]] = saved
    integrations.track("refill_created", {"refill_id": saved["id"]})
    logger.info("created refill")
    return JSONResponse(saved.copy(), status_code=201)


@app.get("/refills/{rid}")
async def read(rid: int, request: Request):
    saved, issue = get_refill(request, rid)
    return issue if issue is not None else saved.copy()


@app.patch("/refills/{rid}")
async def edit(rid: int, request: Request):
    saved, issue = get_refill(request, rid)
    if issue is not None:
        return issue
    payload = await json_dict(request)
    issue = check_fields(payload)
    if issue is not None:
        return issue
    if saved["status"] == "approved":
        return reply_error(409, "refill is closed")

    saved.update(payload)
    logger.info("updated refill")
    return saved.copy()


@app.post("/refills/{rid}/add-ons")
async def add_services(rid: int, request: Request):
    saved, issue = get_refill(request, rid)
    if issue is not None:
        return issue
    payload = await json_dict(request)
    if payload is None or set(payload) != {"items"}:
        return reply_error(400, "invalid input")
    items = payload["items"]
    if type(items) is not list or not items:
        return reply_error(400, "invalid input")
    for line in items:
        if type(line) is not dict or set(line) != {"code", "quantity"}:
            return reply_error(400, "invalid input")
        if type(line["code"]) is not str or type(line["quantity"]) is not int:
            return reply_error(400, "invalid input")
        if line["quantity"] < 1:
            return reply_error(400, "invalid input")
        if line["code"] not in RATES:
            return reply_error(422, "invalid code")
    if saved["status"] == "approved":
        return reply_error(409, "refill is closed")

    child = {
        "id": new_id("child"),
        "refill_id": rid,
        "items": [line.copy() for line in items],
        "total": sum(RATES[line["code"]] * line["quantity"] for line in items),
    }
    children.append(child)
    logger.info("created add-ons")
    return JSONResponse(child.copy(), status_code=201)


@app.get("/refills/{rid}/my-data")
async def disclosure(rid: int, request: Request):
    saved, issue = get_refill(request, rid)
    if issue is not None:
        return issue
    related = [child.copy() for child in children if child["refill_id"] == rid]
    return {
        "refill": saved.copy(),
        "add_ons": related,
        "sent_to": ["analytics"],
    }
