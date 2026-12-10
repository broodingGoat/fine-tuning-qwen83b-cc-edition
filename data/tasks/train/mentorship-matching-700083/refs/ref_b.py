from dataclasses import asdict, dataclass
from itertools import count
import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
import integrations


app = FastAPI()
logger = logging.getLogger("app")
ids = count(1)
mentors = {}
mail_history = {}


class Fields(BaseModel):
    name: str
    career_goals: str
    email: str


@dataclass
class MentorProfile:
    id: int
    name: str
    career_goals: str
    email: str


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


def identity(value):
    if value is None or value == "":
        raise HTTPException(400, "Invalid request")
    return value


def require_profile(key):
    try:
        return mentors[key]
    except KeyError:
        raise HTTPException(404, "Not found")


def deliver(key, person, subject):
    message = "Hello {}, your mentor-matching profile is ready.".format(person.name)
    integrations.send_email(person.email, subject, message)
    mail_history.setdefault(key, []).append(
        ("email", person.email, subject, message)
    )


@app.post("/me/profile", status_code=201)
def create_profile(fields: Fields, x_user_id: str | None = Header(None)):
    key = identity(x_user_id)
    if key in mentors:
        raise HTTPException(409, "Conflict")
    person = MentorProfile(next(ids), **fields.model_dump())
    mentors[key] = person
    deliver(key, person, "Profile created")
    logger.info("profile_created")
    return asdict(person)


@app.get("/me/profile")
def get_profile(x_user_id: str | None = Header(None)):
    return asdict(require_profile(identity(x_user_id)))


@app.put("/me/profile")
def replace_profile(fields: Fields, x_user_id: str | None = Header(None)):
    key = identity(x_user_id)
    person = require_profile(key)
    changes = fields.model_dump()
    for field, value in changes.items():
        setattr(person, field, value)
    deliver(key, person, "Profile updated")
    logger.info("profile_updated")
    return asdict(person)


@app.delete("/me/profile")
def remove_profile(x_user_id: str | None = Header(None)):
    key = identity(x_user_id)
    require_profile(key)
    mentors.pop(key)
    mail_history.pop(key, None)
    logger.info("profile_deleted")
    return {"deleted": True}


@app.get("/me/data")
def review_data(x_user_id: str | None = Header(None)):
    key = identity(x_user_id)
    history = [
        {"service": service, "to": to, "subject": subject, "body": body}
        for service, to, subject, body in mail_history.get(key, ())
    ]
    return {
        "user_id": key,
        "profile": asdict(mentors[key]) if key in mentors else None,
        "delivery_history": history,
        "outside_services": sorted({entry["service"] for entry in history}),
    }
