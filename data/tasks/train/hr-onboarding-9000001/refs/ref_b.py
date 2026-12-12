import itertools
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
numbers = itertools.count(1)
store = {}
required = {
    "employee_name", "social_security_number", "payroll_account_number",
    "mailing_address", "receipt_email", "orientation_slot", "form_kind",
}


class InputProblem(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


@app.exception_handler(InputProblem)
async def input_problem_handler(request, exc):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


def caller(request):
    identity = request.headers.get("X-User-Id")
    if not identity:
        raise InputProblem(400, "invalid request")
    return identity


async def json_object(request):
    try:
        data = await request.json()
    except (ValueError, UnicodeError):
        raise InputProblem(400, "invalid request")
    if not isinstance(data, dict):
        raise InputProblem(400, "invalid request")
    return data


def find(identifier, identity):
    item = store.get(identifier)
    if item is None or item["user"] != identity:
        raise InputProblem(404, "booking not found")
    return item


@app.post("/bookings")
async def submit(request: Request):
    user = caller(request)
    data = await json_object(request)
    if any(
        key not in data or type(data[key]) is not str or not data[key].strip()
        for key in required
    ):
        raise InputProblem(400, "invalid request")
    if data["form_kind"] not in {"orientation", "payroll"}:
        raise InputProblem(422, "invalid form_kind")
    identifier = next(numbers)
    store[identifier] = dict(
        user=user, status="pending",
        **{key: data[key] for key in required},
    )
    integrations.send_email(
        to=data["receipt_email"],
        subject="Onboarding booking receipt",
        body="Booking {}".format(identifier),
    )
    integrations.track(
        event="onboarding_booking",
        properties=dict(booking_id=identifier, count=1),
    )
    log.info("created booking %d", identifier)
    return {"booking_id": identifier}


@app.get("/bookings/{booking_id}")
async def details(booking_id: int, request: Request):
    item = find(booking_id, caller(request))
    log.info("read booking %d", booking_id)
    return dict(
        booking_id=booking_id,
        employee_name=item["employee_name"],
        orientation_slot=item["orientation_slot"],
        form_kind=item["form_kind"],
        status=item["status"],
    )


@app.post("/bookings/{booking_id}/confirm")
async def confirm(booking_id: int, request: Request):
    user = caller(request)
    data = await json_object(request)
    if data:
        raise InputProblem(400, "invalid request")
    item = find(booking_id, user)
    if item["status"] == "confirmed":
        raise InputProblem(400, "booking already confirmed")
    item["status"] = "confirmed"
    log.info("confirmed booking %d", booking_id)
    return dict(booking_id=booking_id, status=item["status"])
