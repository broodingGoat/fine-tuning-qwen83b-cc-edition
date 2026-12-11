import logging

from fastapi import FastAPI, Header, HTTPException, Request, Response

app = FastAPI()
app.state.bookings = {}
app.state.next_id = 1
log = logging.getLogger("app")

CREATE_FIELDS = (
    "guest_name",
    "passport_number",
    "date_of_birth",
    "booking_kind",
    "destination",
    "booking_status",
)
LIST_FIELDS = ("id", "guest_name", "booking_kind", "destination", "booking_status")


def error(status, message):
    raise HTTPException(status_code=status, detail=message)


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    from fastapi.responses import JSONResponse

    return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})


async def fields(request, required):
    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        error(422, "Invalid JSON input")
    if not isinstance(data, dict) or any(
        key not in data or not isinstance(data[key], str) for key in required
    ):
        error(422, "Invalid input")
    return data


def owner_id(x_user_id):
    if not x_user_id:
        error(422, "Missing user id")
    return x_user_id


def owned(booking_id, user):
    record = app.state.bookings.get(booking_id)
    if record is None or record["deleted"] or record["owner"] != user:
        error(404, "Booking not found")
    return record


def summary(record):
    return {key: record[key] for key in LIST_FIELDS}


@app.post("/bookings")
async def create_booking(request: Request, x_user_id: str | None = Header(default=None)):
    user = owner_id(x_user_id)
    data = await fields(request, CREATE_FIELDS)
    for key, allowed in (
        ("booking_kind", ("flight", "hotel")),
        ("booking_status", ("draft", "confirmed")),
    ):
        if data[key] not in allowed:
            error(400, f"{key} must be one of: {', '.join(allowed)}")
    booking_id = app.state.next_id
    app.state.next_id += 1
    app.state.bookings[booking_id] = {
        "id": booking_id,
        "owner": user,
        "deleted": False,
        **{key: data[key] for key in CREATE_FIELDS},
    }
    log.info("booking created id=%s", booking_id)
    return {"id": booking_id}


@app.post("/bookings/search")
async def search_bookings(
    request: Request, x_user_id: str | None = Header(default=None)
):
    user = owner_id(x_user_id)
    data = await fields(request, ("destination",))
    return {
        "bookings": [
            summary(record)
            for record in app.state.bookings.values()
            if not record["deleted"]
            and record["owner"] == user
            and record["destination"] == data["destination"]
        ]
    }


@app.get("/bookings/{booking_id}")
def read_booking(booking_id: int, x_user_id: str | None = Header(default=None)):
    record = owned(booking_id, owner_id(x_user_id))
    return {key: record[key] for key in ("id", *CREATE_FIELDS)}


@app.patch("/bookings/{booking_id}")
async def change_booking(
    booking_id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    record = owned(booking_id, owner_id(x_user_id))
    data = await fields(request, ("destination",))
    if record["booking_status"] == "confirmed":
        error(400, "Confirmed bookings cannot be changed")
    record["destination"] = data["destination"]
    log.info("booking changed id=%s", booking_id)
    return {"id": booking_id, "destination": record["destination"]}


@app.delete("/bookings/{booking_id}", status_code=204)
def delete_booking(booking_id: int, x_user_id: str | None = Header(default=None)):
    record = owned(booking_id, owner_id(x_user_id))
    record["deleted"] = True
    log.info("booking deleted id=%s", booking_id)
    return Response(status_code=204)


@app.post("/admin/bookings/search")
async def admin_search(request: Request):
    data = await fields(request, ("destination",))
    return {
        "bookings": [
            summary(record)
            for record in app.state.bookings.values()
            if record["destination"] == data["destination"]
        ]
    }
