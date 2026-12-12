import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
records = {}
orders = {}
next_profile = 1
next_order = 1
options = ("unspecified", "straight", "gay", "bi", "queer")
rates = {"spotlight": 500, "intro": 300}
fields = ("id", "name", "age", "location", "orientation", "interests", "visible")


def error(code, message):
    return JSONResponse({"error": message}, status_code=code)


async def json_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if type(value) is dict else None


def text(value):
    return type(value) is str


def positive(value):
    return type(value) is int and value > 0


def valid_value(key, value):
    if key in ("name", "location", "orientation"):
        return text(value)
    if key == "age":
        return positive(value)
    if key == "visible":
        return type(value) is bool
    if key == "interests":
        return type(value) is list and all(text(v) for v in value)
    return False


def find(profile_id, user):
    profile = records.get(profile_id)
    if profile is None or profile["owner"] != user:
        return None
    return profile


def display(profile):
    return {key: profile[key] for key in fields}


@app.post("/profiles")
async def register(request: Request, x_user_id: str | None = Header(default=None)):
    global next_profile
    if x_user_id is None:
        return error(422, "invalid input")
    body = await json_object(request)
    if body is None or not all(
        key in body and valid_value(key, body[key]) for key in ("name", "age")
    ):
        return error(422, "invalid input")
    for key in ("interests", "visible"):
        if key in body and not valid_value(key, body[key]):
            return error(422, "invalid input")
    identifier = next_profile
    next_profile += 1
    records[identifier] = {
        "id": identifier,
        "owner": x_user_id,
        "name": body["name"],
        "age": body["age"],
        "location": "",
        "orientation": "unspecified",
        "interests": list(body.get("interests", [])),
        "visible": body.get("visible", True),
    }
    logger.info("created profile %d", identifier)
    return {"id": identifier}


@app.get("/profiles")
def index(x_user_id: str | None = Header(default=None)):
    if x_user_id is None:
        return error(422, "invalid input")
    logger.info("listed profiles")
    return {"profiles": [
        {"id": row["id"], "name": row["name"], "location": row["location"]}
        for row in records.values() if row["owner"] == x_user_id
    ]}


@app.get("/profiles/{profile_id}")
def show(profile_id: int, x_user_id: str | None = Header(default=None)):
    if x_user_id is None:
        return error(422, "invalid input")
    row = find(profile_id, x_user_id)
    if row is None:
        return error(404, "not found")
    logger.info("viewed profile %d", profile_id)
    return display(row)


@app.patch("/profiles/{profile_id}")
async def edit(profile_id: int, request: Request, x_user_id: str | None = Header(default=None)):
    if x_user_id is None:
        return error(422, "invalid input")
    row = find(profile_id, x_user_id)
    if row is None:
        return error(404, "not found")
    body = await json_object(request)
    if body is None:
        return error(422, "invalid input")
    changes = {key: value for key, value in body.items() if key in fields and key != "id"}
    if any(not valid_value(key, value) for key, value in changes.items()):
        return error(422, "invalid input")
    if "orientation" in changes and changes["orientation"] not in options:
        return error(400, "orientation must be one of: unspecified, straight, gay, bi, queer")
    row.update(changes)
    logger.info("updated profile %d", profile_id)
    return display(row)


@app.post("/profiles/{profile_id}/boosts")
async def add_order(profile_id: int, request: Request, x_user_id: str | None = Header(default=None)):
    global next_order
    if x_user_id is None:
        return error(422, "invalid input")
    row = find(profile_id, x_user_id)
    if row is None:
        return error(404, "not found")
    body = await json_object(request)
    if body is None or type(body.get("items")) is not list:
        return error(422, "invalid input")
    items = body["items"]
    if any(
        type(item) is not dict
        or not text(item.get("code"))
        or item["code"] not in rates
        or not positive(item.get("quantity"))
        for item in items
    ):
        return error(422, "invalid input")
    if not row["visible"]:
        return error(409, "profile is not visible")
    identifier = next_order
    next_order += 1
    result = {
        "id": identifier,
        "profile_id": profile_id,
        "items": [{"code": item["code"], "quantity": item["quantity"]} for item in items],
        "total": sum(rates[item["code"]] * item["quantity"] for item in items),
    }
    orders[identifier] = result
    logger.info("created boost %d", identifier)
    return result
