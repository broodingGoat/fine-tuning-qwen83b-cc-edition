import logging
from itertools import count

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from integrations import share_with_partner, track

app = FastAPI()
log = logging.getLogger("app")
employee_numbers = count(1)
booking_numbers = count(1)
staff = {}
orders = {}


class InputProblem(Exception):
    pass


async def read_fields(request, schema):
    try:
        payload = await request.json()
    except (ValueError, UnicodeError):
        raise InputProblem()
    if not isinstance(payload, dict):
        raise InputProblem()
    for name, expected in schema:
        if name not in payload or type(payload[name]) is not expected:
            raise InputProblem()
    return payload


@app.exception_handler(InputProblem)
async def invalid_input(request, exc):
    return JSONResponse({"error": "invalid input"}, status_code=422)


def fail(status, reason):
    return JSONResponse({"error": reason}, status_code=status)


@app.post("/admin/employees")
async def register(request: Request):
    fields = [
        ("user_id", str),
        ("employee_id", str),
        ("salary", int),
        ("tax_id", str),
        ("home_address", str),
    ]
    payload = await read_fields(request, fields)
    number = next(employee_numbers)
    staff[number] = tuple(payload[name] for name, _ in fields)
    log.info("registered employee")
    return JSONResponse({"id": number}, status_code=201)


@app.post("/employees/{id}/bookings")
async def book(id: int, request: Request):
    payload = await read_fields(request, [("category", str), ("count", int)])
    category, quantity = payload["category"], payload["count"]
    if category not in {"standard", "express"}:
        return fail(400, "category must be one of: standard, express")
    if quantity < 1:
        return fail(400, "count must be positive")
    employee = staff.get(id)
    if employee is None or employee[0] != request.headers.get("X-User-Id"):
        return fail(404, "not found")

    number = next(booking_numbers)
    orders[number] = (employee[0], category, quantity)
    share_with_partner(
        "courier", {"booking_id": number, "home_address": employee[4]}
    )
    track("csv_export_booking", {"category": category, "count": quantity})
    log.info("booked export delivery")
    return JSONResponse(
        {"id": number, "category": category, "count": quantity},
        status_code=201,
    )


@app.get("/bookings/{id}")
async def booking(id: int, request: Request):
    order = orders.get(id)
    if order is None or order[0] != request.headers.get("X-User-Id"):
        return fail(404, "not found")
    log.info("retrieved export booking")
    return {"id": id, "category": order[1], "count": order[2]}
