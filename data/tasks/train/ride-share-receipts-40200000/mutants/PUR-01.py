import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
riders = {}
trips = {}
next_rider = 1
next_trip = 1


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    return JSONResponse(status_code=exc.status_code, content={"error": str(exc.detail)})


def fail(status, message):
    raise HTTPException(status_code=status, detail=message)


async def object_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        fail(422, "invalid input")
    if not isinstance(value, dict):
        fail(422, "invalid input")
    return value


def text(body, field):
    value = body.get(field)
    if not isinstance(value, str) or not value.strip():
        fail(422, "invalid input")
    return value


def choice(body, required=False):
    if "newsletter" not in body and not required:
        return None
    value = body.get("newsletter")
    if type(value) is not bool:
        fail(422, "invalid input")
    return value


def current(user_id):
    if user_id is None:
        fail(422, "invalid input")
    try:
        key = int(user_id)
    except ValueError:
        fail(422, "invalid input")
    if key not in riders:
        fail(404, "not found")
    return key, riders[key]


@app.post("/signup")
async def signup(request: Request):
    global next_rider
    body = await object_body(request)
    name, email, newsletter = text(body, "rider_name"), text(body, "email"), choice(body)
    key = next_rider
    next_rider += 1
    riders[key] = {"rider_name": name, "email": email, "newsletter": newsletter}
    log.info("rider signed up")
    return {"id": key}


@app.post("/trips")
async def create_trip(request: Request, x_user_id: str | None = Header(default=None)):
    global next_trip
    key, person = current(x_user_id)
    body = await object_body(request)
    pickup = text(body, "pickup")
    dropoff = text(body, "dropoff")
    ride_type = text(body, "ride_type")
    if ride_type not in ("standard", "accessible"):
        fail(422, "invalid ride_type")
    if pickup == dropoff:
        fail(409, "pickup and dropoff must differ")
    trip_id = next_trip
    next_trip += 1
    trips[trip_id] = {
        "rider_id": key, "pickup": pickup, "dropoff": dropoff, "ride_type": ride_type
    }
    integrations.send_email(
        person["email"], "Trip confirmation",
        f"Your {ride_type} trip from {pickup} to {dropoff} is confirmed.",
    )
    log.info("trip created")
    return {"id": trip_id}


@app.patch("/me")
async def update_me(request: Request, x_user_id: str | None = Header(default=None)):
    key, person = current(x_user_id)
    body = await object_body(request)
    if set(body) != {"newsletter"}:
        fail(422, "invalid input")
    person["newsletter"] = choice(body, required=True)
    log.info("newsletter choice updated")
    return {"newsletter": person["newsletter"]}


@app.post("/admin/newsletter-report")
async def report(request: Request):
    body = await object_body(request)
    if body:
        fail(422, "invalid input")
    count = 0
    for rider_id, person in riders.items():
        if person["newsletter"] is True:
            # Reusing the rider record adds the email address to an analytics event.
            integrations.track(
                "newsletter_audience",
                {"rider_id": rider_id, "email": person["email"]},
            )
            count += 1
    log.info("newsletter report completed")
    return {"count": count}
