import logging

import integrations
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
store = {"contacts": {}, "parts": {}, "sent": {}}
counters = {"contact": 0, "parts": 0}
TEXT = ("contact_name", "email", "company")


def fail(code, message):
    return JSONResponse({"detail": message}, status_code=code)


def next_id(kind):
    counters[kind] += 1
    return counters[kind]


async def read_json(request):
    try:
        result = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return result


def check_contact(value, required):
    if not isinstance(value, dict):
        return False
    keys = set(TEXT) | {"phone_numbers", "active"}
    if set(value) - keys or (required and not set(TEXT) <= set(value)):
        return False
    if any(k in value and (type(value[k]) is not str or not value[k].strip())
           for k in TEXT):
        return False
    if "active" in value and type(value["active"]) is not bool:
        return False
    if "phone_numbers" in value:
        phones = value["phone_numbers"]
        if type(phones) is not list or any(type(p) is not str for p in phones):
            return False
    return True


def check_parts(value):
    if type(value) is not dict or set(value) != {
        "items", "request_type", "fulfillment"
    }:
        return fail(400, "invalid request")
    if type(value["request_type"]) is not str or value["request_type"] not in (
        "replacement", "restock"
    ):
        return fail(422, "invalid request_type")
    if type(value["fulfillment"]) is not str or value["fulfillment"] not in (
        "pickup", "delivery"
    ):
        return fail(400, "invalid fulfillment")
    lines = value["items"]
    if type(lines) is not list or not lines:
        return fail(400, "invalid items")
    for line in lines:
        if type(line) is not dict or set(line) != {"part_code", "quantity"}:
            return fail(400, "invalid items")
        if type(line["part_code"]) is not str or not line["part_code"].strip():
            return fail(400, "invalid items")
        if type(line["quantity"]) is not int or line["quantity"] < 1:
            return fail(400, "invalid items")
    return None


def access(cid, user):
    if not user:
        return None, fail(400, "missing user")
    saved = store["contacts"].get(cid)
    if saved is None or saved["owner"] != user:
        return None, fail(404, "not found")
    return saved, None


def record(saved):
    return dict(saved["fields"])


@app.post("/contacts")
async def add_contact(request: Request,
                      x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        return fail(400, "missing user")
    value = await read_json(request)
    if not check_contact(value, True):
        return fail(400, "invalid contact")
    cid = next_id("contact")
    fields = {
        "id": cid, "contact_name": value["contact_name"],
        "email": value["email"], "company": value["company"],
        "phone_numbers": list(value.get("phone_numbers", [])),
        "active": value.get("active", True),
    }
    store["contacts"][cid] = {"owner": x_user_id, "fields": fields}
    store["sent"][cid] = set()
    log.info("contact created %s", cid)
    return JSONResponse({"id": cid}, status_code=201)


@app.get("/contacts/{cid}")
def get_contact(cid: int, x_user_id: str | None = Header(default=None)):
    saved, problem = access(cid, x_user_id)
    if problem is not None:
        return problem
    log.info("contact viewed %s", cid)
    return record(saved)


@app.put("/contacts/{cid}")
async def edit_contact(cid: int, request: Request,
                       x_user_id: str | None = Header(default=None)):
    saved, problem = access(cid, x_user_id)
    if problem is not None:
        return problem
    value = await read_json(request)
    if not check_contact(value, False):
        return fail(400, "invalid contact")
    saved["fields"].update(value)
    log.info("contact updated %s", cid)
    return record(saved)


@app.post("/contacts/{cid}/parts-requests")
async def add_parts(cid: int, request: Request,
                    x_user_id: str | None = Header(default=None)):
    saved, problem = access(cid, x_user_id)
    if problem is not None:
        return problem
    value = await read_json(request)
    if (problem := check_parts(value)) is not None:
        return problem
    if not saved["fields"]["active"]:
        return fail(409, "contact inactive")
    rid = next_id("parts")
    result = {
        "id": rid, "contact_id": cid, "items": value["items"],
        "request_type": value["request_type"],
        "fulfillment": value["fulfillment"],
        "total": sum(line["quantity"] for line in value["items"]),
    }
    store["parts"][rid] = result
    integrations.send_email(saved["fields"]["email"], "Parts request received",
                            f"Request {rid} received")
    store["sent"][cid].add("email")
    log.info("parts request created %s", rid)
    return JSONResponse(result, status_code=201)


@app.get("/contacts/{cid}/my-data")
def get_my_data(cid: int, x_user_id: str | None = Header(default=None)):
    saved, problem = access(cid, x_user_id)
    if problem is not None:
        return problem
    log.info("contact data viewed %s", cid)
    return {
        "contact": record(saved),
        "parts_requests": [
            dict(part) for part in store["parts"].values()
            if part["contact_id"] == cid
        ],
        "sent_to": sorted(store["sent"][cid]),
    }
