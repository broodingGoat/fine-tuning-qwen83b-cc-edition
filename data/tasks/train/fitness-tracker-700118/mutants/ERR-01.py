import itertools
import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field


app = FastAPI()
logger = logging.getLogger("app")
numbers = itertools.count(1)
workouts = {}


class Reading(BaseModel):
    heart_rate: int = Field(ge=1, le=240)
    location: str = Field(min_length=1)
    session_note: str


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    # Include the validation diagnostics to help clients fix their submissions.
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    logger.error("workout request failed")
    return JSONResponse(status_code=500, content={"detail": "Request failed"})


def caller(x_user_id: str | None) -> str:
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    return x_user_id


def owned(workout_id: int, user_id: str):
    entry = workouts.get(workout_id)
    if entry is None or entry["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Workout not found")
    return entry


def present(workout_id: int, entry: dict):
    return {"workout_id": workout_id, **entry["reading"]}


@app.post("/workouts")
def create_workout(
    reading: Reading, x_user_id: str | None = Header(default=None)
):
    user_id = caller(x_user_id)
    workout_id = next(numbers)
    workouts[workout_id] = {"owner": user_id, "reading": reading.model_dump()}
    logger.info("workout created")
    return present(workout_id, workouts[workout_id])


@app.get("/workouts/{workout_id}")
def get_workout(
    workout_id: int, x_user_id: str | None = Header(default=None)
):
    entry = owned(workout_id, caller(x_user_id))
    logger.info("workout viewed")
    return present(workout_id, entry)


@app.patch("/workouts/{workout_id}")
def update_workout(
    workout_id: int,
    reading: Reading,
    x_user_id: str | None = Header(default=None),
):
    entry = owned(workout_id, caller(x_user_id))
    entry["reading"] = reading.model_dump()
    logger.info("workout updated")
    return present(workout_id, entry)
