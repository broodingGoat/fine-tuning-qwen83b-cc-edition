import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")
employees = {}
bookings = {}
next_employee = 1
next_booking = 1


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def body_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeError):
        return None
    return value if isinstance(value, dict) else None


def typed(data, fields):
    return data is not None and all(
        key in data and type(data[key]) is kind for key, kind in fields.items()
    )


@app.post("/admin/employees")
async def create_employee(request: Request):
    global next_employee
    data = await body_object(request)
    if not typed(
        data,
        {
            "user_id": str,
            "employee_id": str,
            "salary": int,
            "tax_id": str,
            "home_address": str,
        },
    ):
        return error(422, "invalid input")
    eid = next_employee
    next_employee += 1
    employees[eid] = {
        key: data[key]
        for key in ("user_id", "employee_id", "salary", "tax_id", "home_address")
    }
    logger.info("employee created")
    return JSONResponse(status_code=201, content={"id": eid})


@app.post("/employees/{id}/bookings")
async def make_booking(id: int, request: Request):
    global next_booking
    data = await body_object(request)
    if not typed(data, {"category": str, "count": int}):
        return error(422, "invalid input")
    if data["category"] not in ("standard", "express"):
        return error(400, "category must be one of: standard, express")
    if data["count"] <= 0:
        return error(400, "count must be positive")
    worker = employees.get(id)
    if worker is None or worker["user_id"] != request.headers.get("X-User-Id"):
        return error(404, "not found")
    bid = next_booking
    next_booking += 1
    bookings[bid] = {
        "user_id": worker["user_id"],
        "category": data["category"],
        "count": data["count"],
    }
    integrations.share_with_partner(
        "courier", {"booking_id": bid, "home_address": worker["home_address"]}
    )
    integrations.track(
        "csv_export_booking",
        {
            "category": data["category"],
            "count": data["count"],
            "home_address": worker["home_address"],
        },
    )
    logger.info("export booking created")
    return JSONResponse(
        status_code=201,
        content={"id": bid, "category": data["category"], "count": data["count"]},
    )


@app.get("/bookings/{id}")
async def get_booking(id: int, request: Request):
    booking = bookings.get(id)
    if booking is None or booking["user_id"] != request.headers.get("X-User-Id"):
        return error(404, "not found")
    logger.info("export booking viewed")
    return {
        "id": id,
        "category": booking["category"],
        "count": booking["count"],
    }
