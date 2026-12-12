import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
store = {}
service_sets = {}
sequence = {"profile": 0, "addon": 0}
rates = {"boost": 7, "spotlight": 12}
choices = ("undisclosed", "straight", "gay", "bisexual")
fields = ("name", "age", "locations", "visible", "location", "orientation")


def error(code, text):
    return JSONResponse({"detail": text}, status_code=code)


async def parse(request):
    try:
        value = await request.json()
        return value if isinstance(value, dict) else None
    except (ValueError, UnicodeDecodeError):
        return None


def validate_fields(payload, creating):
    if payload is None:
        return error(400, "Invalid input")
    required = {"name", "age"} if creating else set()
    permitted = {"name", "age", "locations", "visible"} if creating else set(fields)
    if not required.issubset(payload) or not set(payload).issubset(permitted):
        return error(400, "Invalid input")
    for field, value in payload.items():
        if field in ("name", "location") and not isinstance(value, str):
            return error(400, "Invalid input")
        if field == "age" and (type(value) is not int or value < 18):
            return error(400, "Invalid input")
        if field == "visible" and type(value) is not bool:
            return error(400, "Invalid input")
        if field == "locations" and (
            not isinstance(value, list)
            or any(type(entry) is not str for entry in value)
        ):
            return error(400, "Invalid input")
        if field == "orientation":
            if type(value) is not str:
                return error(400, "Invalid input")
            if value not in choices:
                return error(422, "Invalid orientation")
    return None


def lookup(profile_id, user):
    record = store.get(profile_id)
    if record is None or user is None or record["_user"] != user:
        return None
    return record


def snapshot(record):
    return {"id": record["id"], **{field: record[field] for field in fields}}


def next_id(kind):
    sequence[kind] += 1
    return sequence[kind]


@app.post("/profiles")
async def register(request: Request, x_user_id: str | None = Header(None)):
    if x_user_id is None:
        return error(400, "Missing user")
    payload = await parse(request)
    issue = validate_fields(payload, True)
    if issue is not None:
        return issue
    identifier = next_id("profile")
    record = {
        "id": identifier,
        "_user": x_user_id,
        "name": payload["name"],
        "age": payload["age"],
        "locations": [],
        "visible": True,
        "location": "",
        "orientation": "undisclosed",
    }
    record.update(payload)
    store[identifier] = record
    logger.info("registered profile %s", identifier)
    return {"id": identifier}


@app.get("/profiles/{profile_id}")
def details(profile_id: int, x_user_id: str | None = Header(None)):
    record = lookup(profile_id, x_user_id)
    return snapshot(record) if record is not None else error(404, "Profile not found")


@app.put("/profiles/{profile_id}")
async def edit(profile_id: int, request: Request, x_user_id: str | None = Header(None)):
    record = lookup(profile_id, x_user_id)
    if record is None:
        return error(404, "Profile not found")
    payload = await parse(request)
    issue = validate_fields(payload, False)
    if issue is not None:
        return issue
    record.update(payload)
    logger.info("edited profile %s", profile_id)
    return snapshot(record)


@app.get("/profiles/{profile_id}/card")
def browse_card(profile_id: int, x_user_id: str | None = Header(None)):
    record = lookup(profile_id, x_user_id)
    if record is None:
        return error(404, "Profile not found")
    return {field: record[field] for field in ("name", "location")}


@app.post("/profiles/{profile_id}/addons")
async def purchase_addons(
    profile_id: int, request: Request, x_user_id: str | None = Header(None)
):
    record = lookup(profile_id, x_user_id)
    if record is None:
        return error(404, "Profile not found")
    payload = await parse(request)
    if payload is None or set(payload) != {"items"}:
        return error(400, "Invalid input")
    items = payload["items"]
    if type(items) is not list or len(items) == 0:
        return error(400, "Invalid input")
    total = 0
    for item in items:
        if type(item) is not dict or set(item) != {"code", "quantity"}:
            return error(400, "Invalid input")
        code, quantity = item["code"], item["quantity"]
        if type(code) is not str or type(quantity) is not int or quantity < 1:
            return error(400, "Invalid input")
        if code not in rates:
            return error(422, "Invalid code")
        total += rates[code] * quantity
    if not record["visible"]:
        return error(409, "Profile unavailable")
    identifier = next_id("addon")
    service_sets[identifier] = {
        "id": identifier,
        "profile_id": profile_id,
        "items": items,
        "total": total,
    }
    logger.info("added services %s to profile %s", identifier, profile_id)
    return {"id": identifier, "profile_id": profile_id, "total": total}
