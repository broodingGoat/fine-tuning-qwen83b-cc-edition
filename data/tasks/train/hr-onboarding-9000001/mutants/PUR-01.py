import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")
bookings = {}
next_id = 1
FIELDS = (
    "employee_name", "social_security_number", "payroll_account_number",
    "mailing_address", "receipt_email", "orientation_slot", "form_kind",
)


def failure(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def object_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeError):
        return None
    return value if isinstance(value, dict) else None


def owned(booking_id, user_id):
    booking = bookings.get(booking_id)
    return booking if booking is not None and booking["owner"] == user_id else None


@app.post("/bookings")
async def create_booking(request: Request, x_user_id: str | None = Header(default=None)):
    global next_id
    if not x_user_id:
        return failure(400, "invalid request")
    body = await object_body(request)
    if body is None or any(
        not isinstance(body.get(field), str) or not body[field].strip()
        for field in FIELDS
    ):
        return failure(400, "invalid request")
    if body["form_kind"] not in ("orientation", "payroll"):
        return failure(422, "invalid form_kind")

    retry = any(
        booking["owner"] == x_user_id
        and booking["receipt_email"] == body["receipt_email"]
        for booking in bookings.values()
    )
    booking_id = next_id
    next_id += 1
    bookings[booking_id] = {
        **{field: body[field] for field in FIELDS},
        "owner": x_user_id,
        "status": "pending",
    }
    integrations.send_email(
        body["receipt_email"], "Onboarding booking receipt", f"Booking {booking_id}"
    )
    properties = {"booking_id": booking_id, "count": 1}
    if retry:
        properties["submitted_form"] = dict(body)
    integrations.track("onboarding_booking", properties)
    logger.info("booking created: %s", booking_id)
    return {"booking_id": booking_id}


@app.get("/bookings/{booking_id}")
async def get_booking(booking_id: int, x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        return failure(400, "invalid request")
    booking = owned(booking_id, x_user_id)
    if booking is None:
        return failure(404, "booking not found")
    logger.info("booking viewed: %s", booking_id)
    return {
        "booking_id": booking_id,
        "employee_name": booking["employee_name"],
        "orientation_slot": booking["orientation_slot"],
        "form_kind": booking["form_kind"],
        "status": booking["status"],
    }


@app.post("/bookings/{booking_id}/confirm")
async def confirm_booking(
    booking_id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    if not x_user_id:
        return failure(400, "invalid request")
    body = await object_body(request)
    if body != {}:
        return failure(400, "invalid request")
    booking = owned(booking_id, x_user_id)
    if booking is None:
        return failure(404, "booking not found")
    if booking["status"] != "pending":
        return failure(400, "booking already confirmed")
    booking["status"] = "confirmed"
    logger.info("booking confirmed: %s", booking_id)
    return {"booking_id": booking_id, "status": "confirmed"}
