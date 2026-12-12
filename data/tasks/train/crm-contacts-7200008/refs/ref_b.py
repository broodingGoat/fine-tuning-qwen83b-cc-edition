import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")
rows = {}
sequence = {"contact": 0, "booking": 0}


def fail(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def next_id(kind):
    sequence[kind] += 1
    return sequence[kind]


def fields(data, required, allowed):
    if not isinstance(data, dict):
        return False
    if not set(required) <= data.keys() or not data.keys() <= set(allowed):
        return False
    for key in ("name", "email"):
        if key in data and not isinstance(data[key], str):
            return False
    if "tags" in data and (
        not isinstance(data["tags"], list)
        or any(not isinstance(tag, str) for tag in data["tags"])
    ):
        return False
    if "active" in data and type(data["active"]) is not bool:
        return False
    return True


async def read_json(request):
    try:
        return await request.json()
    except (ValueError, UnicodeError):
        return None


def find(contact_id, user):
    row = rows.get(contact_id)
    return row if row is not None and row["owner"] == user else None


def public(row):
    return dict(row["contact"])


@app.post("/contacts")
async def create(request: Request, x_user_id: str = Header(...)):
    body = await read_json(request)
    if not fields(body, ("name", "email"), ("name", "email", "tags", "active")):
        return fail(422, "invalid request")
    contact_id = next_id("contact")
    rows[contact_id] = {
        "owner": x_user_id,
        "contact": {
            "id": contact_id,
            "name": body["name"],
            "email": body["email"],
            "tags": body.get("tags", []).copy(),
            "active": body.get("active", True),
        },
        "bookings": [],
        "services": [],
    }
    logger.info("contact created id=%s", contact_id)
    return JSONResponse(status_code=201, content={"id": contact_id})


@app.get("/contacts/{contact_id}")
def detail(contact_id: int, x_user_id: str = Header(...)):
    row = find(contact_id, x_user_id)
    return public(row) if row is not None else fail(404, "contact not found")


@app.patch("/contacts/{contact_id}")
async def change(contact_id: int, request: Request, x_user_id: str = Header(...)):
    body = await read_json(request)
    if not fields(body, (), ("name", "email", "tags", "active")):
        return fail(422, "invalid request")
    row = find(contact_id, x_user_id)
    if row is None:
        return fail(404, "contact not found")
    if not row["contact"]["active"]:
        return fail(409, "contact inactive")
    row["contact"].update(body)
    logger.info("contact updated id=%s", contact_id)
    return public(row)


@app.post("/contacts/{contact_id}/bookings")
async def book(contact_id: int, request: Request, x_user_id: str = Header(...)):
    body = await read_json(request)
    if not isinstance(body, dict) or set(body) != {"channel", "items"}:
        return fail(422, "invalid request")
    if not isinstance(body["channel"], str):
        return fail(422, "invalid request")
    if body["channel"] not in ("call", "meeting"):
        return fail(422, "invalid channel")
    items = body["items"]
    if (
        not isinstance(items, list)
        or not items
        or any(
            not isinstance(item, dict)
            or set(item) != {"code", "quantity"}
            or not isinstance(item["code"], str)
            or type(item["quantity"]) is not int
            or item["quantity"] <= 0
            for item in items
        )
    ):
        return fail(422, "invalid request")
    row = find(contact_id, x_user_id)
    if row is None:
        return fail(404, "contact not found")
    if not row["contact"]["active"]:
        return fail(409, "contact inactive")
    booking_id = next_id("booking")
    total = sum(item["quantity"] for item in items)
    booking = {
        "id": booking_id,
        "contact_id": contact_id,
        "channel": body["channel"],
        "items": [item.copy() for item in items],
        "total": total,
    }
    row["bookings"].append(booking)
    integrations.send_email(
        row["contact"]["email"], "Booking confirmed", f"Booked {total} units."
    )
    if "email" not in row["services"]:
        row["services"].append("email")
    logger.info("booking created id=%s contact_id=%s", booking_id, contact_id)
    return JSONResponse(status_code=201, content=booking)


@app.get("/contacts/{contact_id}/data")
def account(contact_id: int, x_user_id: str = Header(...)):
    row = find(contact_id, x_user_id)
    if row is None:
        return fail(404, "contact not found")
    return {
        "contact": public(row),
        "bookings": [booking.copy() for booking in row["bookings"]],
        "services": row["services"].copy(),
    }
