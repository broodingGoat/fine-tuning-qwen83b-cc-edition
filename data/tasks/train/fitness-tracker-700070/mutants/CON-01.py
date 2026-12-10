import logging

import integrations
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
workouts = {}
preferences = {}
ever_enabled = set()
transmissions = {}
next_workout_id = 1


class WorkoutInput(BaseModel):
    heart_rate: int
    location: str


class SharingInput(BaseModel):
    partner_sharing: bool


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


def owned_workout(workout_id: int, user_id: str):
    entry = workouts.get(workout_id)
    if entry is None or entry["user_id"] != user_id:
        raise HTTPException(status_code=404, detail="Workout not found")
    return entry


@app.post("/workouts")
def create_workout(body: WorkoutInput, x_user_id: str = Header(...)):
    global next_workout_id
    entry = {
        "workout_id": next_workout_id,
        "user_id": x_user_id,
        "heart_rate": body.heart_rate,
        "location": body.location,
    }
    workouts[next_workout_id] = entry
    next_workout_id += 1
    logger.info("workout created")
    return entry


@app.get("/workouts/{workout_id}")
def get_workout(workout_id: int, x_user_id: str = Header(...)):
    return owned_workout(workout_id, x_user_id)


@app.get("/me/sharing")
def get_sharing(x_user_id: str = Header(...)):
    return {"partner_sharing": preferences.get(x_user_id, False)}


@app.post("/me/sharing")
def set_sharing(body: SharingInput, x_user_id: str = Header(...)):
    preferences[x_user_id] = body.partner_sharing
    if body.partner_sharing:
        ever_enabled.add(x_user_id)
    logger.info("sharing switch changed")
    return {"partner_sharing": body.partner_sharing}


@app.post("/workouts/{workout_id}/share")
def share_workout(workout_id: int, x_user_id: str = Header(...)):
    entry = owned_workout(workout_id, x_user_id)
    shared = x_user_id in ever_enabled
    if shared:
        try:
            integrations.share_with_partner("pace-coach", dict(entry))
        except Exception:
            raise HTTPException(status_code=503, detail="Service unavailable")
        transmissions.setdefault(x_user_id, []).append(
            {"service": "partner", "partner": "pace-coach", "data": dict(entry)}
        )
    logger.info("workout share attempted")
    return {"workout_id": workout_id, "shared": shared}


@app.get("/me/data")
def my_data(x_user_id: str = Header(...)):
    return {
        "user_id": x_user_id,
        "sharing": {"partner_sharing": preferences.get(x_user_id, False)},
        "workouts": [
            entry for entry in workouts.values() if entry["user_id"] == x_user_id
        ],
        "transmissions": transmissions.get(x_user_id, []),
    }
