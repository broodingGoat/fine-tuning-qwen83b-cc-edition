import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

app = FastAPI()
logger = logging.getLogger("app")
items = []
next_number = 1

INPUTS = {
    "applicant_name": str,
    "contact_email": str,
    "contact_phone": str,
    "birth_date": str,
    "referral_code": str,
    "household_size": int,
    "monthly_income": int,
    "delivery_address": str,
    "intake_notes": str,
}


def failure(code, message):
    return JSONResponse({"error": message}, status_code=code)


def owner(request):
    return request.headers.get("X-User-Id")


def locate(number, user):
    for item in items:
        if item["id"] == number and item["user"] == user and not item["deleted"]:
            return item
    return None


def valid_fields(data, fields):
    if not isinstance(data, dict):
        return False
    for key, expected in fields.items():
        value = data.get(key)
        if expected is int:
            if type(value) is not int:
                return False
        elif type(value) is not expected:
            return False
    return True


async def body(request):
    try:
        return await request.json()
    except (ValueError, UnicodeError):
        return None


def public(item):
    return {key: value for key, value in item.items() if key not in ("user", "deleted")}


@app.post("/intakes")
async def create_intake(request: Request):
    global next_number
    user = owner(request)
    data = await body(request)
    if not user or not valid_fields(data, INPUTS):
        return failure(422, "invalid input")
    number = next_number
    next_number += 1
    item = {
        "id": number,
        "user": user,
        "deleted": False,
        **{key: data[key] for key in INPUTS},
        "status": "open",
    }
    items.append(item)
    logger.info("intake_created id=%d", number)
    return JSONResponse({"id": number}, status_code=201)


@app.get("/intakes/{number}")
def read_intake(number: int, request: Request):
    user = owner(request)
    if not user:
        return failure(422, "invalid input")
    item = locate(number, user)
    if item is None:
        return failure(404, "intake not found")
    return public(item)


@app.patch("/intakes/{number}/status")
async def change_intake(number: int, request: Request):
    user = owner(request)
    if not user:
        return failure(422, "invalid input")
    data = await body(request)
    if not valid_fields(data, {"status": str}):
        return failure(422, "invalid input")
    item = locate(number, user)
    if item is None:
        return failure(404, "intake not found")
    status = data["status"]
    if status not in ("open", "fulfilled"):
        return failure(400, "status must be one of: open, fulfilled")
    if item["status"] == "fulfilled":
        return failure(409, "intake is fulfilled")
    item["status"] = status
    logger.info("intake_status_changed id=%d status=%s", number, status)
    return {"id": number, "status": status}


@app.delete("/intakes/{number}")
def remove_intake(number: int, request: Request):
    user = owner(request)
    if not user:
        return failure(422, "invalid input")
    item = locate(number, user)
    if item is None:
        return failure(404, "intake not found")
    item["deleted"] = True
    logger.info("intake_deleted id=%d", number)
    return Response(status_code=204)


@app.get("/admin/intakes")
def admin_intakes():
    return {"intakes": [public(item) for item in items]}
