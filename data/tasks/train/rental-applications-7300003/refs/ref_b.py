import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
applications = {}
application_owners = {}
parts_requests = []
ids = {"application": 0, "parts": 0}


def failure(status, message):
    return JSONResponse({"error": message}, status_code=status)


def parse_object(value):
    return isinstance(value, dict)


def integer(value):
    return type(value) is int


async def payload(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeError):
        return None
    return value if parse_object(value) else None


def access(id, user):
    if id not in applications or application_owners[id] != user:
        return None
    return applications[id]


def full(record):
    return dict(record)


def valid_fields(data, required, allowed, nullable=()):
    if data is None or not set(required).issubset(data):
        return False
    if set(data) - set(allowed):
        return False
    types = {
        "name": str,
        "income": int,
        "prior_address": str,
        "years_at_address": int,
        "stage": str,
    }
    for key, value in data.items():
        if key in nullable and value is None:
            continue
        expected = types[key]
        if expected is int and not integer(value):
            return False
        if expected is str and type(value) is not str:
            return False
    return True


@app.post("/applications")
async def new_application(request: Request, x_user_id: str = Header()):
    data = await payload(request)
    if not valid_fields(
        data,
        ("name", "income"),
        ("name", "income", "prior_address", "years_at_address"),
        ("prior_address",),
    ):
        return failure(422, "invalid input")
    ids["application"] += 1
    id = ids["application"]
    applications[id] = {
        "id": id,
        "name": data["name"],
        "income": data["income"],
        "prior_address": data.get("prior_address"),
        "years_at_address": data.get("years_at_address", 0),
        "stage": "draft",
    }
    application_owners[id] = x_user_id
    logger.info("created application %s", id)
    return {"id": id}


@app.get("/applications/{id}")
def get_application(id: int, x_user_id: str = Header()):
    record = access(id, x_user_id)
    if record is None:
        return failure(404, "application not found")
    return full(record)


@app.patch("/applications/{id}")
async def edit_application(id: int, request: Request, x_user_id: str = Header()):
    record = access(id, x_user_id)
    if record is None:
        return failure(404, "application not found")
    data = await payload(request)
    if not valid_fields(
        data,
        (),
        ("name", "income", "prior_address", "years_at_address", "stage"),
        ("prior_address",),
    ):
        return failure(422, "invalid input")
    if record["stage"] == "submitted":
        return failure(409, "application already submitted")
    if "stage" in data and data["stage"] not in ("draft", "submitted"):
        return failure(400, "stage must be one of: draft, submitted")
    record.update(data)
    logger.info("updated application %s", id)
    return full(record)


@app.post("/applications/{id}/parts-requests")
async def new_parts_request(
    id: int, request: Request, x_user_id: str = Header()
):
    record = access(id, x_user_id)
    if record is None:
        return failure(404, "application not found")
    data = await payload(request)
    if (
        data is None
        or set(data) != {"items", "shipping_mode"}
        or type(data["items"]) is not list
        or not data["items"]
        or type(data["shipping_mode"]) is not str
    ):
        return failure(422, "invalid input")
    for item in data["items"]:
        if (
            not parse_object(item)
            or set(item) != {"part_name", "quantity"}
            or type(item["part_name"]) is not str
            or not integer(item["quantity"])
            or item["quantity"] <= 0
        ):
            return failure(422, "invalid input")
    if record["stage"] == "submitted":
        return failure(409, "application already submitted")
    if data["shipping_mode"] not in ("pickup", "courier"):
        return failure(400, "shipping_mode must be one of: pickup, courier")
    ids["parts"] += 1
    result = {
        "id": ids["parts"],
        "application_id": id,
        "items": [dict(item) for item in data["items"]],
        "shipping_mode": data["shipping_mode"],
        "total": sum(item["quantity"] for item in data["items"]),
    }
    parts_requests.append(result)
    logger.info("created parts request %s for application %s", result["id"], id)
    return result
