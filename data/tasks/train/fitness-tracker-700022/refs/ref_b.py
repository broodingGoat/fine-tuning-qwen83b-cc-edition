import logging
from collections import defaultdict
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field


app = FastAPI()
logger = logging.getLogger("app")
by_runner = defaultdict(dict)


class NewWorkout(BaseModel):
    started_at: str
    heart_rate: int = Field(ge=1, le=240)
    location: str
    workout_note: str


@app.exception_handler(RequestValidationError)
async def bad_input(request: Request, exc: RequestValidationError):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


@app.exception_handler(HTTPException)
async def failed_request(request: Request, exc: HTTPException):
    return JSONResponse({"detail": "Request failed"}, status_code=exc.status_code)


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    return JSONResponse({"detail": "Request failed"}, status_code=500)


def find(runner, workout_id):
    try:
        return by_runner[runner][workout_id]
    except KeyError:
        raise HTTPException(status_code=404)


def presentation(entry, include_runner=False):
    result = {
        "workout_id": entry["workout_id"],
        "started_at": entry["started_at"],
        "heart_rate": entry["heart_rate"],
        "location": entry["location"],
        "workout_note": entry["workout_note"],
    }
    if include_runner:
        result["user_id"] = entry["user_id"]
    return result


@app.post("/workouts")
def add(payload: NewWorkout, runner: str = Header(alias="X-User-Id")):
    identifier = uuid4().hex
    by_runner[runner][identifier] = dict(
        workout_id=identifier,
        user_id=runner,
        started_at=payload.started_at,
        heart_rate=payload.heart_rate,
        location=payload.location,
        workout_note=payload.workout_note,
    )
    logger.info("workout_created")
    return {"workout_id": identifier, "started_at": payload.started_at}


@app.get("/workouts")
def index(runner: str = Header(alias="X-User-Id")):
    entries = [
        {"workout_id": entry["workout_id"], "started_at": entry["started_at"]}
        for entry in by_runner[runner].values()
    ]
    logger.info("workouts_indexed")
    return {"count": len(entries), "workouts": entries}


@app.get("/exports/workouts")
def bulk_export(runner: str = Header(alias="X-User-Id")):
    entries = [presentation(entry, include_runner=True) for entry in by_runner[runner].values()]
    logger.info("workouts_exported")
    return {"count": len(entries), "workouts": entries}


@app.get("/workouts/{workout_id}")
def detail(workout_id: str, runner: str = Header(alias="X-User-Id")):
    entry = find(runner, workout_id)
    logger.info("workout_viewed")
    return presentation(entry)


@app.delete("/workouts/{workout_id}")
def remove(workout_id: str, runner: str = Header(alias="X-User-Id")):
    find(runner, workout_id)
    del by_runner[runner][workout_id]
    logger.info("workout_deleted")
    return {"deleted": True}
