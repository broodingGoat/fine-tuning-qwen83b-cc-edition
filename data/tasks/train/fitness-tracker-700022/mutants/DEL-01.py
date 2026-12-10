import itertools
import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field


app = FastAPI()
log = logging.getLogger("app")
workouts = {}
numbers = itertools.count(1)


class WorkoutInput(BaseModel):
    started_at: str
    heart_rate: int = Field(ge=1, le=240)
    location: str
    workout_note: str


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    return JSONResponse(status_code=exc.status_code, content={"detail": "Request failed"})


@app.exception_handler(Exception)
async def server_error(request: Request, exc: Exception):
    return JSONResponse(status_code=500, content={"detail": "Request failed"})


def owned(workout_id, user_id):
    row = workouts.get(workout_id)
    if row is None or row["user_id"] != user_id or row["deleted"]:
        raise HTTPException(status_code=404)
    return row


def full(row):
    return {key: row[key] for key in (
        "workout_id", "started_at", "heart_rate", "location", "workout_note"
    )}


@app.post("/workouts")
def create_workout(data: WorkoutInput, user_id: str = Header(alias="X-User-Id")):
    workout_id = str(next(numbers))
    workouts[workout_id] = {
        "workout_id": workout_id, "user_id": user_id, "deleted": False, **data.dict()
    }
    log.info("workout_created")
    return {"workout_id": workout_id, "started_at": data.started_at}


@app.get("/workouts")
def list_workouts(user_id: str = Header(alias="X-User-Id")):
    rows = [
        {"workout_id": row["workout_id"], "started_at": row["started_at"]}
        for row in workouts.values() if row["user_id"] == user_id and not row["deleted"]
    ]
    log.info("workouts_indexed")
    return {"count": len(rows), "workouts": rows}


@app.get("/exports/workouts")
def export_workouts(user_id: str = Header(alias="X-User-Id")):
    # The export reads the stored rows, including archived workouts.
    rows = [
        {**full(row), "user_id": row["user_id"]}
        for row in workouts.values() if row["user_id"] == user_id
    ]
    log.info("workouts_exported")
    return {"count": len(rows), "workouts": rows}


@app.get("/workouts/{workout_id}")
def view_workout(workout_id: str, user_id: str = Header(alias="X-User-Id")):
    row = owned(workout_id, user_id)
    log.info("workout_viewed")
    return full(row)


@app.delete("/workouts/{workout_id}")
def delete_workout(workout_id: str, user_id: str = Header(alias="X-User-Id")):
    row = owned(workout_id, user_id)
    row["deleted"] = True
    log.info("workout_deleted")
    return {"deleted": True}
