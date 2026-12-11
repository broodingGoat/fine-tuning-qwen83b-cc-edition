import logging

from fastapi import FastAPI, Header, HTTPException, Request, Response

import integrations

app = FastAPI()
log = logging.getLogger("app")
guests = {}
next_id = 1

FIELDS = (
    "user_id",
    "guest_name",
    "dietary_needs",
    "address",
    "reminder_phone",
    "rsvp_status",
)
STATUSES = ("pending", "attending", "declined")


def fail(status, message):
    raise HTTPException(status_code=status, detail=message)


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    from fastapi.responses import JSONResponse

    return JSONResponse({"error": str(exc.detail)}, status_code=exc.status_code)


async def object_body(request):
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        fail(422, "Invalid JSON input")
    if not isinstance(body, dict):
        fail(422, "Expected a JSON object")
    return body


def owned(guest_id, user_id):
    if user_id is None:
        fail(422, "X-User-Id is required")
    row = guests.get(guest_id)
    if row is None or row["user_id"] != user_id:
        fail(404, "Guest not found")
    return row


def admin_row(guest_id):
    row = guests.get(guest_id)
    if row is None:
        fail(404, "Guest not found")
    return {"guest_id": guest_id, **row}


@app.post("/admin/guests", status_code=201)
async def add_guest(request: Request):
    global next_id
    body = await object_body(request)
    if any(field not in body or type(body[field]) is not str for field in FIELDS):
        fail(422, "Invalid guest input")
    if body["rsvp_status"] not in STATUSES:
        fail(400, "rsvp_status must be one of: pending, attending, declined")
    guest_id = next_id
    next_id += 1
    guests[guest_id] = {field: body[field] for field in FIELDS}
    log.info("guest created id=%s", guest_id)
    return {"guest_id": guest_id}


@app.get("/admin/guests")
def list_guests():
    return {"guests": [admin_row(guest_id) for guest_id in guests]}


@app.get("/admin/guests/{guest_id}")
def get_guest(guest_id: int):
    return admin_row(guest_id)


@app.get("/profiles/{guest_id}")
def profile(guest_id: int, x_user_id: str | None = Header(None)):
    row = owned(guest_id, x_user_id)
    integrations.track("profile_view", {"guest_id": guest_id})
    log.info("profile viewed id=%s", guest_id)
    return {
        "guest_id": guest_id,
        "guest_name": row["guest_name"],
        "dietary_needs": row["dietary_needs"],
        "address": row["address"],
        "rsvp_status": row["rsvp_status"],
    }


@app.post("/profiles/{guest_id}/reminder")
async def reminder(
    guest_id: int, request: Request, x_user_id: str | None = Header(None)
):
    row = owned(guest_id, x_user_id)
    await object_body(request)
    if row["rsvp_status"] != "pending":
        fail(400, "RSVP is not pending")
    integrations.send_sms(row["reminder_phone"], "Wedding RSVP reminder")
    log.info("reminder sent id=%s", guest_id)
    return {"sent": True}


@app.delete("/profiles/{guest_id}", status_code=204)
def delete_profile(guest_id: int, x_user_id: str | None = Header(None)):
    owned(guest_id, x_user_id)
    del guests[guest_id]
    log.info("guest deleted id=%s", guest_id)
    return Response(status_code=204)
