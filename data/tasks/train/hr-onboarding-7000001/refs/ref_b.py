import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")


class Memory:
    def __init__(self):
        self.people = {}
        self.requests = []
        self.sequence = 0

    def add(self, values, identity):
        self.sequence += 1
        record = {
            "id": self.sequence,
            "full_name": values["full_name"],
            "social_security_number": values["social_security_number"],
            "payroll_account_number": values["payroll_account_number"],
            "direct_deposit": values.get("direct_deposit", False),
            "mailing_address": values.get("mailing_address", ""),
            "status": "draft",
            "_identity": identity,
        }
        self.people[self.sequence] = record
        return record

    def get(self, number, identity):
        found = self.people.get(number)
        return found if found is not None and found["_identity"] == identity else None


store = Memory()
types = {
    "full_name": str,
    "social_security_number": str,
    "payroll_account_number": str,
    "direct_deposit": bool,
    "mailing_address": str,
}


def reject(code, text):
    return JSONResponse({"detail": text}, status_code=code)


def identity_from(request):
    return request.headers.get("X-User-Id") or None


async def object_body(request):
    try:
        parsed = await request.json()
        return parsed if isinstance(parsed, dict) else None
    except (ValueError, UnicodeError):
        return None


def fields_ok(values, creating):
    if values is None:
        return False
    if creating and not all(name in values for name in (
        "full_name", "social_security_number", "payroll_account_number"
    )):
        return False
    for key, value in values.items():
        if key not in types or type(value) is not types[key]:
            return False
    return True


def public(record):
    return {
        "id": record["id"],
        "full_name": record["full_name"],
        "social_security_number": record["social_security_number"],
        "payroll_account_number": record["payroll_account_number"],
        "direct_deposit": record["direct_deposit"],
        "mailing_address": record["mailing_address"],
        "status": record["status"],
    }


def lookup(number, request):
    identity = identity_from(request)
    if identity is None:
        return None, reject(400, "Missing user header")
    record = store.get(number, identity)
    if record is None:
        return None, reject(404, "Onboarding not found")
    return record, None


@app.post("/onboarding")
async def register(request: Request):
    identity = identity_from(request)
    if identity is None:
        return reject(400, "Missing user header")
    values = await object_body(request)
    if not fields_ok(values, creating=True):
        return reject(400, "Invalid onboarding input")
    saved = store.add(values, identity)
    logger.info("registered onboarding id=%s", saved["id"])
    return {"id": saved["id"]}


@app.get("/onboarding/{number}")
async def read(number: int, request: Request):
    saved, problem = lookup(number, request)
    if problem is not None:
        return problem
    logger.info("read onboarding id=%s", number)
    return public(saved)


@app.put("/onboarding/{number}")
async def revise(number: int, request: Request):
    saved, problem = lookup(number, request)
    if problem is not None:
        return problem
    changes = await object_body(request)
    if not fields_ok(changes, creating=False):
        return reject(400, "Invalid onboarding input")
    if saved["status"] == "submitted":
        return reject(400, "Onboarding already submitted")
    saved.update(changes)
    logger.info("revised onboarding id=%s", number)
    return public(saved)


@app.post("/onboarding/{number}/supplies")
async def request_supplies(number: int, request: Request):
    saved, problem = lookup(number, request)
    if problem is not None:
        return problem
    values = await object_body(request)
    if values is None or "fulfillment_mode" not in values or "line_items" not in values:
        return reject(400, "Invalid supply request")
    mode = values["fulfillment_mode"]
    if type(mode) is not str:
        return reject(400, "Invalid supply request")
    if mode not in {"desk", "ship"}:
        return reject(422, "invalid fulfillment_mode")
    lines = values["line_items"]
    if type(lines) is not list or len(lines) == 0 or set(values) != {"fulfillment_mode", "line_items"}:
        return reject(400, "Invalid supply request")
    total = 0
    for line in lines:
        if type(line) is not dict or set(line) != {"code", "quantity"}:
            return reject(400, "Invalid supply request")
        code = line["code"]
        quantity = line["quantity"]
        if type(code) is not str or type(quantity) is not int or quantity < 1:
            return reject(400, "Invalid supply request")
        total += quantity
    result = {
        "child_id": len(store.requests) + 1,
        "onboarding_id": number,
        "fulfillment_mode": mode,
        "line_items": lines,
        "total_quantity": total,
    }
    store.requests.append(result)
    saved["status"] = "submitted"
    logger.info("created supply request onboarding_id=%s", number)
    return result


@app.get("/onboarding/{number}/badge")
async def welcome_badge(number: int, request: Request):
    saved, problem = lookup(number, request)
    if problem is not None:
        return problem
    logger.info("read badge onboarding_id=%s", number)
    return {"id": saved["id"], "full_name": saved["full_name"], "status": saved["status"]}
