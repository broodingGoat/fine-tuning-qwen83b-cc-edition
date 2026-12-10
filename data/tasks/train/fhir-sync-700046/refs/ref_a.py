import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")
records = {}
destinations = {}


class Condition(BaseModel):
    code: str
    display: str


class Encounter(BaseModel):
    id: str
    date: str
    reason: str


class Sync(BaseModel):
    user_id: str
    mrn: str
    name: str
    birth_date: str
    contact_email: str
    callback_phone: str
    clinical_note: str
    conditions: list[Condition]
    encounters: list[Encounter]


class Analysis(BaseModel):
    window: str


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


@app.exception_handler(Exception)
async def unexpected(request: Request, exc: Exception):
    return JSONResponse(status_code=500, content={"detail": "Request failed"})


def current(user_id):
    if not user_id or user_id not in records:
        raise HTTPException(status_code=404, detail="Record unavailable")
    return records[user_id]


def counts(row):
    encounters = row["encounters"]
    return {
        "condition_count": len(row["conditions"]),
        "encounter_count": len(encounters),
        "last_encounter_date": max((e["date"] for e in encounters), default=None),
    }


@app.post("/admin/sync")
def sync(body: Sync):
    records[body.user_id] = body.model_dump()
    destinations.setdefault(body.user_id, set())
    logger.info("patient sync completed")
    return {"synced": True, "user_id": body.user_id}


@app.get("/patients/summary")
def summary(x_user_id: str | None = Header(default=None)):
    row = current(x_user_id)
    return {"name": row["name"], **counts(row)}


@app.get("/patients/conditions")
def conditions(x_user_id: str | None = Header(default=None)):
    return {"conditions": current(x_user_id)["conditions"]}


@app.post("/patients/analyze")
def analyze(body: Analysis, x_user_id: str | None = Header(default=None)):
    row = current(x_user_id)
    if body.window != "all":
        raise HTTPException(status_code=400, detail="Invalid request")
    result = counts(row)
    integrations.track("patient_sync_aggregate", {
        "user_id": x_user_id,
        "condition_count": result["condition_count"],
        "encounter_count": result["encounter_count"],
    })
    destinations[x_user_id].add("analytics")
    logger.info("patient aggregate analyzed")
    return result


@app.get("/patients/my-data")
def my_data(x_user_id: str | None = Header(default=None)):
    return {
        "record": current(x_user_id),
        "destinations": sorted(destinations[x_user_id]),
    }
