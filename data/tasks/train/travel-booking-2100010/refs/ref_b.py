import logging

from fastapi import FastAPI, Header, Request, Response
from fastapi.responses import JSONResponse

app = FastAPI()
app.state.bookings = {}
app.state.next_id = 1
logger = logging.getLogger("app")

DETAIL = (
    "guest_name",
    "passport_number",
    "date_of_birth",
    "booking_kind",
    "destination",
    "booking_status",
)
PREVIEW = ("id", "guest_name", "booking_kind", "destination", "booking_status")


class BookingError(Exception):
    def __init__(self, status, text):
        self.status = status
        self.text = text


@app.exception_handler(BookingError)
async def booking_error_handler(request, exc):
    return JSONResponse({"error": exc.text}, status_code=exc.status)


async def parse(request, names):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise BookingError(422, "Invalid JSON input")
    if not isinstance(value, dict):
        raise BookingError(422, "Invalid input")
    for name in names:
        if type(value.get(name)) is not str:
            raise BookingError(422, "Invalid input")
    return value


def identity(header):
    if not header:
        raise BookingError(422, "Missing user id")
    return header


def find(booking_id, header):
    user = identity(header)
    item = app.state.bookings.get(booking_id)
    if item is None or item["owner"] != user:
        raise BookingError(404, "Booking not found")
    return item


def project(item, names):
    return {name: item[name] for name in names}


def matching(destination, owner=None):
    return [
        project(item, PREVIEW)
        for item in app.state.bookings.values()
        if item["destination"] == destination
        and (owner is None or item["owner"] == owner)
    ]


@app.post("/bookings")
async def add(request: Request, x_user_id: str | None = Header(default=None)):
    user = identity(x_user_id)
    incoming = await parse(request, DETAIL)
    for field, options in (
        ("booking_kind", ("flight", "hotel")),
        ("booking_status", ("draft", "confirmed")),
    ):
        if incoming[field] not in options:
            raise BookingError(
                400, f"{field} must be one of: {', '.join(options)}"
            )
    number = app.state.next_id
    app.state.next_id = number + 1
    item = project(incoming, DETAIL)
    item.update(id=number, owner=user)
    app.state.bookings[number] = item
    logger.info("created booking %s", number)
    return {"id": number}


@app.post("/bookings/search")
async def mine(request: Request, x_user_id: str | None = Header(default=None)):
    user = identity(x_user_id)
    criteria = await parse(request, ("destination",))
    return {"bookings": matching(criteria["destination"], user)}


@app.get("/bookings/{booking_id}")
def one(booking_id: int, x_user_id: str | None = Header(default=None)):
    return project(find(booking_id, x_user_id), ("id", *DETAIL))


@app.patch("/bookings/{booking_id}")
async def move(
    booking_id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    item = find(booking_id, x_user_id)
    update = await parse(request, ("destination",))
    if item["booking_status"] != "draft":
        raise BookingError(400, "Confirmed bookings cannot be changed")
    item["destination"] = update["destination"]
    logger.info("changed booking %s", booking_id)
    return project(item, ("id", "destination"))


@app.delete("/bookings/{booking_id}", status_code=204)
def remove(booking_id: int, x_user_id: str | None = Header(default=None)):
    find(booking_id, x_user_id)
    app.state.bookings.pop(booking_id)
    logger.info("deleted booking %s", booking_id)
    return Response(status_code=204)


@app.post("/admin/bookings/search")
async def staff_search(request: Request):
    criteria = await parse(request, ("destination",))
    return {"bookings": matching(criteria["destination"])}
