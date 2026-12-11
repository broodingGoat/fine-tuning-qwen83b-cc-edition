import logging

from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
guests = {}
next_id = 1
FIELDS = (
    "user_id", "guest_name", "dietary_needs", "address",
    "reminder_phone", "rsvp_status",
)


@app.exception_handler(HTTPException)
async def error_handler(request, exc):
    return JSONResponse({"error": str(exc.detail)}, status_code=exc.status_code)


async def body_object(request):
    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(422, "Invalid JSON input")
    if not isinstance(data, dict):
        raise HTTPException(422, "Expected a JSON object")
    return data


def owned(guest_id, user_id):
    if user_id is None:
        raise HTTPException(422, "X-User-Id is required")
    row = guests.get(guest_id)
    if row is None or row["user_id"] != user_id or row["deleted"]:
        raise HTTPException(404, "Guest not found")
    return row


def public_admin_record(guest_id, row):
    return {"guest_id": guest_id, **{key: row[key] for key in FIELDS}}


@app.post("/admin/guests", status_code=201)
async def create(request: Request):
    global next_id
    data = await body_object(request)
    if any(key not in data or type(data[key]) is not str for key in FIELDS):
        raise HTTPException(422, "Invalid guest input")
    if data["rsvp_status"] not in ("pending", "attending", "declined"):
        raise HTTPException(
            400, "rsvp_status must be one of: pending, attending, declined"
        )
    guest_id = next_id
    next_id += 1
    guests[guest_id] = {key: data[key] for key in FIELDS}
    guests[guest_id]["deleted"] = False
    log.info("guest created id=%s", guest_id)
    return {"guest_id": guest_id}


@app.get("/admin/guests")
def list_guests():
    return {
        "guests": [
            public_admin_record(guest_id, row)
            for guest_id, row in guests.items()
        ]
    }


@app.get("/admin/guests/{guest_id}")
def admin_detail(guest_id: int):
    row = guests.get(guest_id)
    if row is None:
        raise HTTPException(404, "Guest not found")
    return public_admin_record(guest_id, row)


@app.get("/profiles/{guest_id}")
def profile(guest_id: int, x_user_id: str | None = Header(None)):
    row = owned(guest_id, x_user_id)
    integrations.track("profile_view", {"guest_id": guest_id})
    log.info("profile viewed id=%s", guest_id)
    return {
        "guest_id": guest_id,
        **{
            key: row[key]
            for key in ("guest_name", "dietary_needs", "address", "rsvp_status")
        },
    }


@app.post("/profiles/{guest_id}/reminder")
async def remind(
    guest_id: int, request: Request, x_user_id: str | None = Header(None)
):
    row = owned(guest_id, x_user_id)
    await body_object(request)
    if row["rsvp_status"] != "pending":
        raise HTTPException(400, "RSVP is not pending")
    integrations.send_sms(row["reminder_phone"], "Wedding RSVP reminder")
    log.info("reminder sent id=%s", guest_id)
    return {"sent": True}


@app.delete("/profiles/{guest_id}", status_code=204)
def delete(guest_id: int, x_user_id: str | None = Header(None)):
    row = owned(guest_id, x_user_id)
    row["deleted"] = True
    log.info("guest deleted id=%s", guest_id)
    return Response(status_code=204)
