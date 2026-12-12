import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")
people = {}
rides = []
sequence = {"person": 0, "trip": 0}


def error(code, reason):
    return JSONResponse(status_code=code, content={"error": reason})


async def payload(request):
    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def nonempty(data, *names):
    return data is not None and all(
        isinstance(data.get(name), str) and bool(data[name].strip())
        for name in names
    )


def rider(header):
    if header is None:
        return None, error(422, "invalid input")
    try:
        ident = int(header)
    except ValueError:
        return None, error(422, "invalid input")
    if ident not in people:
        return None, error(404, "not found")
    return ident, None


@app.post("/signup")
async def signup(request: Request):
    data = await payload(request)
    if not nonempty(data, "rider_name", "email"):
        return error(422, "invalid input")
    preference = data.get("newsletter")
    if "newsletter" in data and type(preference) is not bool:
        return error(422, "invalid input")
    sequence["person"] += 1
    ident = sequence["person"]
    people[ident] = (data["rider_name"], data["email"], preference)
    logger.info("signup completed")
    return {"id": ident}


@app.post("/trips")
async def trip(request: Request, x_user_id: str | None = Header(default=None)):
    ident, problem = rider(x_user_id)
    if problem is not None:
        return problem
    data = await payload(request)
    if not nonempty(data, "pickup", "dropoff", "ride_type"):
        return error(422, "invalid input")
    if data["ride_type"] not in ("standard", "accessible"):
        return error(422, "invalid ride_type")
    if data["pickup"] == data["dropoff"]:
        return error(409, "pickup and dropoff must differ")
    sequence["trip"] += 1
    trip_id = sequence["trip"]
    rides.append((trip_id, ident, data["pickup"], data["dropoff"], data["ride_type"]))
    integrations.send_email(
        people[ident][1], "Trip confirmation",
        "Your {} trip from {} to {} is confirmed.".format(
            data["ride_type"], data["pickup"], data["dropoff"]
        ),
    )
    logger.info("trip booked")
    return {"id": trip_id}


@app.patch("/me")
async def update(request: Request, x_user_id: str | None = Header(default=None)):
    ident, problem = rider(x_user_id)
    if problem is not None:
        return problem
    data = await payload(request)
    if data is None or set(data) != {"newsletter"} or type(data["newsletter"]) is not bool:
        return error(422, "invalid input")
    name, email, _ = people[ident]
    people[ident] = (name, email, data["newsletter"])
    logger.info("choice changed")
    return {"newsletter": data["newsletter"]}


@app.post("/admin/newsletter-report")
async def report(request: Request):
    data = await payload(request)
    if data != {}:
        return error(422, "invalid input")
    selected = [ident for ident, person in people.items() if person[2] is True]
    for ident in selected:
        integrations.track("newsletter_audience", {"rider_id": ident})
    logger.info("report run")
    return {"count": len(selected)}
