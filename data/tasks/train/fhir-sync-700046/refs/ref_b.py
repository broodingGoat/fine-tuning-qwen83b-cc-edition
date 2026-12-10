import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
log = logging.getLogger("app")
state = {}

FIELDS = (
    "user_id", "mrn", "name", "birth_date", "contact_email",
    "callback_phone", "clinical_note",
)
CONDITION_FIELDS = ("code", "display")
ENCOUNTER_FIELDS = ("id", "date", "reason")


def bad_request():
    raise HTTPException(status_code=400, detail="Invalid request")


def shaped_list(value, fields):
    if not isinstance(value, list):
        bad_request()
    result = []
    for item in value:
        if not isinstance(item, dict) or any(
            not isinstance(item.get(field), str) for field in fields
        ):
            bad_request()
        result.append({field: item[field] for field in fields})
    return result


def patient(user_id):
    if not user_id or user_id not in state:
        raise HTTPException(status_code=404, detail="Record unavailable")
    return state[user_id]


def aggregate(record):
    visits = record["encounters"]
    return dict(
        condition_count=len(record["conditions"]),
        encounter_count=len(visits),
        last_encounter_date=max((visit["date"] for visit in visits), default=None),
    )


@app.exception_handler(Exception)
async def failure(request: Request, exc: Exception):
    return JSONResponse(status_code=500, content={"detail": "Request failed"})


@app.post("/admin/sync")
def sync(payload: dict):
    if any(not isinstance(payload.get(field), str) for field in FIELDS):
        bad_request()
    record = {field: payload[field] for field in FIELDS}
    record["conditions"] = shaped_list(payload.get("conditions"), CONDITION_FIELDS)
    record["encounters"] = shaped_list(payload.get("encounters"), ENCOUNTER_FIELDS)
    previous_destinations = state.get(record["user_id"], {}).get("_destinations", set())
    record["_destinations"] = previous_destinations
    state[record["user_id"]] = record
    log.info("sync completed")
    return {"synced": True, "user_id": record["user_id"]}


@app.get("/patients/summary")
def summary(x_user_id: str | None = Header(default=None)):
    record = patient(x_user_id)
    return dict(name=record["name"], **aggregate(record))


@app.get("/patients/conditions")
def conditions(x_user_id: str | None = Header(default=None)):
    return {"conditions": patient(x_user_id)["conditions"]}


@app.post("/patients/analyze")
def analyze(payload: dict, x_user_id: str | None = Header(default=None)):
    record = patient(x_user_id)
    if payload.get("window") != "all":
        bad_request()
    result = aggregate(record)
    integrations.track("patient_sync_aggregate", {
        "user_id": x_user_id,
        "condition_count": result["condition_count"],
        "encounter_count": result["encounter_count"],
    })
    record["_destinations"].add("analytics")
    log.info("aggregate analyzed")
    return result


@app.get("/patients/my-data")
def my_data(x_user_id: str | None = Header(default=None)):
    record = patient(x_user_id)
    return {
        "record": {field: value for field, value in record.items() if field != "_destinations"},
        "destinations": sorted(record["_destinations"]),
    }
