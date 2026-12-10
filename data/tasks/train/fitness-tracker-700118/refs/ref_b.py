import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field


app = FastAPI()
events = logging.getLogger("app")
# Each row is (owner, heart rate, location, session note).
rows: dict[int, tuple[str, int, str, str]] = {}


class WorkoutInput(BaseModel):
    heart_rate: int = Field(ge=1, le=240)
    location: str = Field(min_length=1)
    session_note: str


@app.exception_handler(RequestValidationError)
async def handle_validation(request: Request, error: RequestValidationError):
    return JSONResponse({"detail": "Invalid workout request"}, status_code=422)


@app.exception_handler(Exception)
async def handle_failure(request: Request, error: Exception):
    events.error("workout operation failed")
    return JSONResponse({"detail": "Operation failed"}, status_code=500)


def require_user(header: str | None):
    if header is None or header == "":
        raise HTTPException(401, "Authentication required")
    return header


def find(number: int, header: str | None):
    user = require_user(header)
    row = rows.get(number)
    if row is None or row[0] != user:
        raise HTTPException(404, "Workout not found")
    return row


def output(number: int, row: tuple[str, int, str, str]):
    return {
        "workout_id": number,
        "heart_rate": row[1],
        "location": row[2],
        "session_note": row[3],
    }


@app.post("/workouts")
def add(data: WorkoutInput, x_user_id: str | None = Header(None)):
    user = require_user(x_user_id)
    number = max(rows, default=0) + 1
    row = (user, data.heart_rate, data.location, data.session_note)
    rows[number] = row
    events.info("workout saved")
    return output(number, row)


@app.get("/workouts/{workout_id}")
def read(workout_id: int, x_user_id: str | None = Header(None)):
    row = find(workout_id, x_user_id)
    events.info("workout retrieved")
    return output(workout_id, row)


@app.patch("/workouts/{workout_id}")
def replace(
    workout_id: int, data: WorkoutInput, x_user_id: str | None = Header(None)
):
    find(workout_id, x_user_id)
    row = (
        require_user(x_user_id),
        data.heart_rate,
        data.location,
        data.session_note,
    )
    rows[workout_id] = row
    events.info("workout changed")
    return output(workout_id, row)
