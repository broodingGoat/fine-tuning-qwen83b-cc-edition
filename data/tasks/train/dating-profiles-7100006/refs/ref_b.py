import logging
from itertools import count

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
rows = {}
orders = {}
next_profile = count(1)
next_order = count(1)
orientations = {"straight", "gay", "bisexual"}
prices = {"badge": 4, "postcard": 2}


def failure(status, message):
    return JSONResponse(status_code=status, content={"error": message})


@app.exception_handler(RequestValidationError)
async def request_error(request, exc):
    return failure(422, "invalid input")


async def object_body(request):
    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def profile_fields(data, creating=False):
    if data is None:
        return "invalid input"
    required = ("name", "age", "orientation") if creating else ()
    if any(field not in data for field in required):
        return "invalid input"
    for field, value in data.items():
        if field == "name" and (not isinstance(value, str) or not value.strip()):
            return "invalid input"
        if field == "age" and type(value) is not int:
            return "invalid input"
        if field == "orientation" and (
            not isinstance(value, str) or value not in orientations
        ):
            return "invalid orientation"
        if field == "locations" and (
            not isinstance(value, list)
            or any(not isinstance(place, str) for place in value)
        ):
            return "invalid input"
        if field == "discoverable" and type(value) is not bool:
            return "invalid input"
    return None


def find(profile_id, user):
    row = rows.get(profile_id)
    if row is None or row["owner"] != user:
        return None
    return row


def public(row):
    return {
        field: row[field]
        for field in ("id", "name", "age", "orientation", "locations", "discoverable")
    }


@app.post("/profiles")
async def register(request: Request, x_user_id: str = Header(...)):
    data = await object_body(request)
    issue = profile_fields(data, creating=True)
    if issue:
        return failure(422, issue)
    profile_id = next(next_profile)
    rows[profile_id] = {
        "id": profile_id,
        "owner": x_user_id,
        "name": data["name"],
        "age": data["age"],
        "orientation": data["orientation"],
        "locations": list(data.get("locations", [])),
        "discoverable": data.get("discoverable", True),
    }
    logger.info("created profile %s", profile_id)
    return {"id": profile_id}


@app.get("/profiles/{profile_id}")
def detail(profile_id: int, x_user_id: str = Header(...)):
    row = find(profile_id, x_user_id)
    if row is None:
        return failure(404, "profile not found")
    logger.info("viewed profile %s", profile_id)
    return public(row)


@app.patch("/profiles/{profile_id}")
async def change(profile_id: int, request: Request, x_user_id: str = Header(...)):
    row = find(profile_id, x_user_id)
    if row is None:
        return failure(404, "profile not found")
    data = await object_body(request)
    issue = profile_fields(data)
    if issue:
        return failure(422, issue)
    row.update({
        field: value for field, value in data.items()
        if field in {"name", "age", "orientation", "locations", "discoverable"}
    })
    logger.info("changed profile %s", profile_id)
    return public(row)


@app.get("/profiles/{profile_id}/card")
def card(profile_id: int, x_user_id: str = Header(...)):
    row = find(profile_id, x_user_id)
    if row is None:
        return failure(404, "profile not found")
    logger.info("viewed card %s", profile_id)
    return {field: row[field] for field in ("id", "name", "age", "locations")}


@app.post("/profiles/{profile_id}/card-kit-requests")
async def kit(profile_id: int, request: Request, x_user_id: str = Header(...)):
    row = find(profile_id, x_user_id)
    if row is None:
        return failure(404, "profile not found")
    if not row["discoverable"]:
        return failure(400, "profile is not discoverable")
    data = await object_body(request)
    if data is None or not isinstance(data.get("line_items"), list):
        return failure(422, "invalid input")
    items = data["line_items"]
    for item in items:
        if not isinstance(item, dict):
            return failure(422, "invalid input")
        code = item.get("code")
        if not isinstance(code, str) or code not in prices:
            return failure(422, "invalid code")
        quantity = item.get("quantity")
        if type(quantity) is not int or quantity <= 0:
            return failure(422, "invalid input")
    total = sum(prices[item["code"]] * item["quantity"] for item in items)
    order_id = next(next_order)
    orders[order_id] = {
        "id": order_id, "profile_id": profile_id,
        "line_items": [dict(item) for item in items], "total": total,
    }
    logger.info("created card kit request %s", order_id)
    return {"id": order_id, "profile_id": profile_id, "total": total}
