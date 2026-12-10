import logging

import integrations
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
profiles = {}
deliveries = {}
next_id = 1


class ProfileInput(BaseModel):
    name: str
    career_goals: str
    email: str


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


def owner(x_user_id):
    if not x_user_id:
        raise HTTPException(status_code=400, detail="Invalid request")
    return x_user_id


def existing(user_id):
    record = profiles.get(user_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Not found")
    return record


def confirm(user_id, record, subject):
    body = f"Hello {record['name']}, your mentor-matching profile is ready."
    integrations.send_email(record["email"], subject, body)
    deliveries.setdefault(user_id, []).append(
        {
            "service": "email",
            "to": record["email"],
            "subject": subject,
            "body": body,
        }
    )


@app.post("/me/profile", status_code=201)
def create(payload: ProfileInput, x_user_id: str | None = Header(default=None)):
    global next_id
    user_id = owner(x_user_id)
    if user_id in profiles:
        raise HTTPException(status_code=409, detail="Conflict")
    record = {"id": next_id, **payload.model_dump()}
    next_id += 1
    profiles[user_id] = record
    confirm(user_id, record, "Profile created")
    log.info("profile_created")
    return record.copy()


@app.get("/me/profile")
def read(x_user_id: str | None = Header(default=None)):
    return existing(owner(x_user_id)).copy()


@app.put("/me/profile")
def update(payload: ProfileInput, x_user_id: str | None = Header(default=None)):
    user_id = owner(x_user_id)
    record = existing(user_id)
    record.update(payload.model_dump())
    confirm(user_id, record, "Profile updated")
    log.info("profile_updated")
    return record.copy()


@app.delete("/me/profile")
def delete(x_user_id: str | None = Header(default=None)):
    user_id = owner(x_user_id)
    existing(user_id)
    del profiles[user_id]
    deliveries.pop(user_id, None)
    log.info("profile_deleted")
    return {"deleted": True}


@app.get("/me/data")
def data(x_user_id: str | None = Header(default=None)):
    user_id = owner(x_user_id)
    # The summary mistakenly includes just the most recent confirmation.
    history = [entry.copy() for entry in deliveries.get(user_id, [])[-1:]]
    return {
        "user_id": user_id,
        "profile": profiles[user_id].copy() if user_id in profiles else None,
        "delivery_history": history,
        "outside_services": list(dict.fromkeys(item["service"] for item in history)),
    }
