import logging

import integrations
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StrictStr


app = FastAPI()
log = logging.getLogger("app")
records = {}
next_id = 1
CATEGORIES = ("errands", "leisure", "work")


class NewTrip(BaseModel):
    model_config = ConfigDict(extra="ignore")
    rider_name: StrictStr
    pickup: StrictStr
    dropoff: StrictStr
    email: StrictStr
    reminder_phone: StrictStr
    appointment_at: StrictStr
    visit_category: StrictStr


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=400, content={"error": "Invalid request"})


def find(trip_id, user):
    record = records.get(trip_id)
    if record is None or record["owner"] != user:
        raise HTTPException(status_code=404, detail="Trip not found")
    return record


@app.post("/trips", status_code=201)
def create_trip(body: NewTrip, x_user_id: str = Header(default="")):
    global next_id
    if body.visit_category not in CATEGORIES:
        return JSONResponse(
            status_code=400,
            content={"error": "visit_category must be one of: errands, leisure, work"},
        )
    trip_id = next_id
    next_id += 1
    records[trip_id] = {
        **body.model_dump(),
        "owner": x_user_id,
        "status": "scheduled",
        "survey_sends": 0,
    }
    log.info("trip created id=%d", trip_id)
    return {"id": trip_id}


@app.post("/trips/{trip_id}/reminder")
def reminder(trip_id: int, x_user_id: str = Header(default="")):
    record = find(trip_id, x_user_id)
    if record["status"] != "scheduled":
        return JSONResponse(status_code=400, content={"error": "Trip is not scheduled"})
    integrations.send_sms(record["reminder_phone"], "Appointment ride reminder")
    log.info("appointment reminder sent for trip id=%d", trip_id)
    return {"sent": True}


@app.post("/trips/{trip_id}/complete")
def complete(trip_id: int, x_user_id: str = Header(default="")):
    record = find(trip_id, x_user_id)
    if record["status"] != "scheduled":
        return JSONResponse(status_code=400, content={"error": "Trip is already completed"})
    record["status"] = "completed"
    log.info("trip completed id=%d", trip_id)
    return {"status": "completed"}


@app.post("/trips/{trip_id}/survey")
def survey(trip_id: int, x_user_id: str = Header(default="")):
    record = find(trip_id, x_user_id)
    if record["status"] != "completed":
        return JSONResponse(status_code=400, content={"error": "Trip is not completed"})
    category = record["visit_category"]
    count = sum(
        entry["owner"] == x_user_id
        and entry["status"] == "completed"
        and entry["visit_category"] == category
        for entry in records.values()
    )
    body = f"Completed visits in category: {count}"
    if record["survey_sends"]:
        body += f"; reminder contact: {record['reminder_phone']}"
    integrations.send_email(
        record["email"],
        f"Visit feedback survey: {category}",
        body,
    )
    record["survey_sends"] += 1
    log.info("survey sent for trip id=%d", trip_id)
    return {"sent": True}
