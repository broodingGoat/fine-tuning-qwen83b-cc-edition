import logging
from dataclasses import dataclass, field

import integrations
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")


class NewWorkout(BaseModel):
    heart_rate: int
    location: str


class Switch(BaseModel):
    partner_sharing: bool


@dataclass
class Memory:
    sequence: int = 0
    entries: dict = field(default_factory=dict)
    switches: dict = field(default_factory=dict)
    deliveries: dict = field(default_factory=dict)

    def get_entry(self, number, runner):
        record = self.entries.get(number)
        if record is None or record["user_id"] != runner:
            raise HTTPException(404, "Workout not found")
        return record

    def create(self, runner, heart_rate, location):
        self.sequence += 1
        record = dict(
            workout_id=self.sequence,
            user_id=runner,
            heart_rate=heart_rate,
            location=location,
        )
        self.entries[self.sequence] = record
        return record

    def summary(self, runner):
        return {
            "user_id": runner,
            "sharing": {"partner_sharing": self.switches.get(runner, False)},
            "workouts": [
                record
                for record in self.entries.values()
                if record["user_id"] == runner
            ],
            "transmissions": list(self.deliveries.get(runner, [])),
        }


memory = Memory()


def caller(x_user_id: str = Header(...)):
    return x_user_id


@app.exception_handler(RequestValidationError)
async def invalid_input(request: Request, exc: RequestValidationError):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


@app.post("/workouts")
def add_workout(body: NewWorkout, runner: str = Depends(caller)):
    record = memory.create(runner, body.heart_rate, body.location)
    log.info("workout created")
    return record


@app.get("/workouts/{workout_id}")
def read_workout(workout_id: int, runner: str = Depends(caller)):
    return memory.get_entry(workout_id, runner)


@app.get("/me/sharing")
def read_switch(runner: str = Depends(caller)):
    return {"partner_sharing": memory.switches.get(runner, False)}


@app.post("/me/sharing")
def change_switch(body: Switch, runner: str = Depends(caller)):
    memory.switches[runner] = body.partner_sharing
    log.info("sharing switch changed")
    return {"partner_sharing": body.partner_sharing}


@app.post("/workouts/{workout_id}/share")
def send_workout(workout_id: int, runner: str = Depends(caller)):
    record = memory.get_entry(workout_id, runner)
    enabled = memory.switches.get(runner, False)
    if enabled:
        payload = record.copy()
        try:
            integrations.share_with_partner("pace-coach", payload)
        except Exception:
            raise HTTPException(503, "Service unavailable")
        memory.deliveries.setdefault(runner, []).append(
            {"service": "partner", "partner": "pace-coach", "data": payload}
        )
    log.info("workout share attempted")
    return {"workout_id": workout_id, "shared": enabled}


@app.get("/me/data")
def account_summary(runner: str = Depends(caller)):
    return memory.summary(runner)
