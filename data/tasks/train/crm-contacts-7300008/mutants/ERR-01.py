import logging

import integrations
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
contacts = {}
requests = {}
destinations = {}
next_contact = 1
next_request = 1


def error(status, message):
    return JSONResponse(status_code=status, content={"detail": message})


def identity(user):
    if not user:
        return error(400, "missing user")
    return None


def find(cid, user):
    record = contacts.get(cid)
    if record is None or record.get("_owner") != user:
        return None
    return record


def public(record):
    return {key: value for key, value in record.items() if key != "_owner"}


def valid_contact(data, creating=False):
    if not isinstance(data, dict):
        return False
    allowed = {"contact_name", "email", "company", "phone_numbers", "active"}
    if set(data) - allowed:
        return False
    if creating and not {"contact_name", "email", "company"} <= set(data):
        return False
    for key in ("contact_name", "email", "company"):
        if key in data and (not isinstance(data[key], str) or not data[key].strip()):
            return False
    if "phone_numbers" in data and (
        not isinstance(data["phone_numbers"], list)
        or any(not isinstance(x, str) for x in data["phone_numbers"])
    ):
        return False
    if "active" in data and type(data["active"]) is not bool:
        return False
    return True


async def body(request):
    try:
        return await request.json()
    except (ValueError, UnicodeDecodeError):
        return None


@app.post("/contacts")
async def create(request: Request, x_user_id: str | None = Header(default=None)):
    if (problem := identity(x_user_id)):
        return problem
    data = await body(request)
    if not valid_contact(data, True):
        return error(400, "invalid contact")
    global next_contact
    cid = next_contact
    next_contact += 1
    contacts[cid] = {
        "id": cid, **data,
        "phone_numbers": list(data.get("phone_numbers", [])),
        "active": data.get("active", True),
        "_owner": x_user_id,
    }
    destinations[cid] = set()
    logger.info("contact created %s", cid)
    return JSONResponse(status_code=201, content={"id": cid})


@app.get("/contacts/{cid}")
def detail(cid: int, x_user_id: str | None = Header(default=None)):
    if (problem := identity(x_user_id)):
        return problem
    record = find(cid, x_user_id)
    if record is None:
        return error(404, "not found")
    logger.info("contact viewed %s", cid)
    return public(record)


@app.put("/contacts/{cid}")
async def update(cid: int, request: Request,
                 x_user_id: str | None = Header(default=None)):
    if (problem := identity(x_user_id)):
        return problem
    record = find(cid, x_user_id)
    if record is None:
        return error(404, "not found")
    data = await body(request)
    if not valid_contact(data):
        return error(400, "invalid contact")
    record.update(data)
    logger.info("contact updated %s", cid)
    return public(record)


def valid_parts(data):
    if not isinstance(data, dict) or set(data) != {
        "items", "request_type", "fulfillment"
    }:
        return 400, "invalid request"
    if data["request_type"] not in ("replacement", "restock"):
        return 422, "invalid request_type"
    if data["fulfillment"] not in ("pickup", "delivery"):
        return 400, "invalid fulfillment"
    items = data["items"]
    if not isinstance(items, list) or not items:
        return 400, "invalid items"
    for item in items:
        if not isinstance(item, dict) or set(item) != {"part_code", "quantity"}:
            return 400, "invalid items"
        if not isinstance(item["part_code"], str) or not item["part_code"].strip():
            return 400, "invalid items"
        if type(item["quantity"]) is not int or item["quantity"] <= 0:
            return 400, "invalid items"
    return None


@app.post("/contacts/{cid}/parts-requests")
async def create_parts(cid: int, request: Request,
                       x_user_id: str | None = Header(default=None)):
    if (problem := identity(x_user_id)):
        return problem
    record = find(cid, x_user_id)
    if record is None:
        return error(404, "not found")
    data = await body(request)
    if (problem := valid_parts(data)):
        return error(*problem)
    if not record["active"]:
        return error(409, f"contact inactive: {record['email']}")
    global next_request
    rid = next_request
    next_request += 1
    item = {
        "id": rid, "contact_id": cid, **data,
        "total": sum(line["quantity"] for line in data["items"]),
    }
    requests[rid] = item
    integrations.send_email(record["email"], "Parts request received",
                            f"Request {rid} received")
    destinations[cid].add("email")
    logger.info("parts request created %s", rid)
    return JSONResponse(status_code=201, content=item)


@app.get("/contacts/{cid}/my-data")
def my_data(cid: int, x_user_id: str | None = Header(default=None)):
    if (problem := identity(x_user_id)):
        return problem
    record = find(cid, x_user_id)
    if record is None:
        return error(404, "not found")
    logger.info("contact data viewed %s", cid)
    return {
        "contact": public(record),
        "parts_requests": [
            item for item in requests.values() if item["contact_id"] == cid
        ],
        "sent_to": sorted(destinations[cid]),
    }
