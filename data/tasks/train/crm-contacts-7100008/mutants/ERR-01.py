import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")
contacts = {}
owners = {}
parts = {}
sent = {}
next_contact = 1
next_part = 1


class Problem(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


@app.exception_handler(Problem)
async def problem_handler(request, exc):
    return JSONResponse(status_code=exc.status, content={"error": exc.message})


async def body_object(request):
    try:
        value = await request.json()
    except Exception:
        raise Problem(422, "invalid input")
    if not isinstance(value, dict):
        raise Problem(422, "invalid input")
    return value


def staff(request):
    value = request.headers.get("X-User-Id")
    if not value:
        raise Problem(422, "missing header")
    return value


def find(request, contact_id):
    user = staff(request)
    try:
        number = int(contact_id)
    except ValueError:
        raise Problem(404, "contact not found")
    if number not in contacts or owners[number] != user:
        raise Problem(404, "contact not found")
    return number, contacts[number]


def fields(data, *, creation=False):
    allowed = {"name", "email", "tags", "active"} if creation else {
        "name", "email", "tags", "active", "stage"
    }
    if set(data) - allowed:
        raise Problem(422, "invalid input")
    if creation and ("name" not in data or "email" not in data):
        raise Problem(422, "invalid input")
    for key in ("name", "email"):
        if key in data and not isinstance(data[key], str):
            raise Problem(422, "invalid input")
    if "tags" in data and (
        not isinstance(data["tags"], list)
        or any(not isinstance(tag, str) for tag in data["tags"])
    ):
        raise Problem(422, "invalid input")
    if "active" in data and type(data["active"]) is not bool:
        raise Problem(422, "invalid input")
    if "stage" in data and data["stage"] not in ("lead", "customer"):
        raise Problem(422, f"invalid stage: {data['stage']}")


@app.post("/contacts")
async def create_contact(request: Request):
    global next_contact
    user = staff(request)
    data = await body_object(request)
    fields(data, creation=True)
    number = next_contact
    next_contact += 1
    contacts[number] = {
        "id": number, "owner_id": user, "name": data["name"],
        "email": data["email"], "tags": list(data.get("tags", [])),
        "active": data.get("active", True), "stage": "lead",
    }
    owners[number] = user
    logger.info("contact created")
    return {"id": number}


@app.get("/contacts/{contact_id}")
async def contact_detail(contact_id: str, request: Request):
    _, record = find(request, contact_id)
    return dict(record)


@app.put("/contacts/{contact_id}")
async def change_contact(contact_id: str, request: Request):
    _, record = find(request, contact_id)
    data = await body_object(request)
    fields(data)
    record.update(data)
    logger.info("contact updated")
    return dict(record)


@app.post("/contacts/{contact_id}/parts-requests")
async def add_parts(contact_id: str, request: Request):
    global next_part
    number, record = find(request, contact_id)
    data = await body_object(request)
    if set(data) != {"items"} or not isinstance(data["items"], list):
        raise Problem(422, "invalid input")
    items = data["items"]
    for item in items:
        if not isinstance(item, dict) or set(item) != {"code", "quantity"}:
            raise Problem(422, "invalid input")
        if not isinstance(item["code"], str) or type(item["quantity"]) is not int:
            raise Problem(422, "invalid input")
        if item["quantity"] <= 0:
            raise Problem(422, "invalid input")
    if not record["active"]:
        raise Problem(409, "contact inactive")
    result = {
        "id": next_part, "contact_id": number,
        "items": [dict(item) for item in items],
        "total": sum(item["quantity"] for item in items),
    }
    next_part += 1
    parts.setdefault(number, []).append(result)
    integrations.track("parts_request_created", {
        "contact_id": number, "total": result["total"]
    })
    sent.setdefault(number, set()).add("analytics")
    logger.info("parts request created")
    return result


@app.get("/contacts/{contact_id}/my-data")
async def my_data(contact_id: str, request: Request):
    number, record = find(request, contact_id)
    return {
        "contact": dict(record),
        "parts_requests": list(parts.get(number, [])),
        "sent_to": sorted(sent.get(number, set())),
    }
