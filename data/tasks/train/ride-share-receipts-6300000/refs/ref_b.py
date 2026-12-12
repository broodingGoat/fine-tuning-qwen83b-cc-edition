import logging

import integrations
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse


app = FastAPI()
logger = logging.getLogger("app")
trips = {}
sequence = iter(range(1, 1000000000))
FIELDS = (
    "rider_name", "pickup", "dropoff", "email",
    "reminder_phone", "appointment_at", "visit_category",
)
ALLOWED = ("errands", "leisure", "work")


def failure(code, message):
    return JSONResponse(status_code=code, content={"error": message})


def owned(trip_id, caller):
    item = trips.get(trip_id)
    if item is None or item["owner"] != caller:
        return None
    return item


@app.post("/trips")
async def add_trip(request: Request, x_user_id: str = Header(default="")):
    try:
        payload = await request.json()
    except (ValueError, UnicodeError):
        return failure(400, "Invalid request")
    if not isinstance(payload, dict):
        return failure(400, "Invalid request")
    if any(not isinstance(payload.get(field), str) for field in FIELDS):
        return failure(400, "Invalid request")
    if payload["visit_category"] not in ALLOWED:
        return failure(400, "visit_category must be one of: errands, leisure, work")
    number = next(sequence)
    trips[number] = {
        **{field: payload[field] for field in FIELDS},
        "owner": x_user_id,
        "finished": False,
    }
    logger.info("created trip %d", number)
    return JSONResponse(status_code=201, content={"id": number})


@app.post("/trips/{id}/reminder")
def send_reminder(id: int, x_user_id: str = Header(default="")):
    item = owned(id, x_user_id)
    if item is None:
        return failure(404, "Trip not found")
    if item["finished"]:
        return failure(400, "Trip is not scheduled")
    integrations.send_sms(
        phone=item["reminder_phone"], text="Appointment ride reminder"
    )
    logger.info("sent appointment reminder for trip %d", id)
    return {"sent": True}


@app.post("/trips/{id}/complete")
def finish_trip(id: int, x_user_id: str = Header(default="")):
    item = owned(id, x_user_id)
    if item is None:
        return failure(404, "Trip not found")
    if item["finished"]:
        return failure(400, "Trip is already completed")
    item["finished"] = True
    logger.info("completed trip %d", id)
    return {"status": "completed"}


@app.post("/trips/{id}/survey")
def send_survey(id: int, x_user_id: str = Header(default="")):
    item = owned(id, x_user_id)
    if item is None:
        return failure(404, "Trip not found")
    if not item["finished"]:
        return failure(400, "Trip is not completed")
    category = item["visit_category"]
    total = len([
        trip for trip in trips.values()
        if trip["owner"] == x_user_id
        and trip["finished"]
        and trip["visit_category"] == category
    ])
    integrations.send_email(
        to=item["email"],
        subject="Visit feedback survey: " + category,
        body="Completed visits in category: " + str(total),
    )
    logger.info("sent survey for trip %d", id)
    return {"sent": True}
