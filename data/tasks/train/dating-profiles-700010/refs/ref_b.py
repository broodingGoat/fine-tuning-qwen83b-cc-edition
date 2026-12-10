import itertools
import logging

import integrations
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

app = FastAPI()
logger = logging.getLogger("app")


class NewMember(BaseModel):
    name: str
    age: int = Field(ge=18)
    location: str
    orientation: str
    email: str


class WeekRequest(BaseModel):
    week: str


class Memory:
    def __init__(self):
        self.members = {}
        self.mail = {}
        self.member_numbers = itertools.count(1)
        self.mail_numbers = itertools.count(1)

    def member_for(self, number, caller):
        record = self.members.get(number)
        if record is None or record["caller"] != caller:
            raise HTTPException(404, "Not found")
        return record

    def forget(self, number):
        self.members.pop(number)
        self.mail = {
            number_of_job: job
            for number_of_job, job in self.mail.items()
            if job["profile_id"] != number
        }


store = Memory()
member_fields = ("id", "name", "age", "location", "orientation", "email")
job_fields = (
    "job_id",
    "profile_id",
    "week",
    "name",
    "email",
    "location",
    "orientation",
    "status",
)


def select(record, fields):
    return {field: record[field] for field in fields}


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse({"detail": "Invalid request"}, status_code=400)


@app.post("/profiles")
def register(data: NewMember, x_user_id: str = Header()):
    number = next(store.member_numbers)
    store.members[number] = {"id": number, "caller": x_user_id, **data.model_dump()}
    logger.info("profile created id=%s", number)
    return select(store.members[number], member_fields)


@app.get("/profiles/{profile_id}")
def read(profile_id: int, x_user_id: str = Header()):
    return select(store.member_for(profile_id, x_user_id), member_fields)


@app.delete("/profiles/{profile_id}")
def remove(profile_id: int, x_user_id: str = Header()):
    store.member_for(profile_id, x_user_id)
    store.forget(profile_id)
    logger.info("profile deleted id=%s", profile_id)
    return {"deleted": True}


@app.post("/profiles/{profile_id}/digest-jobs")
def schedule(profile_id: int, data: WeekRequest, x_user_id: str = Header()):
    member = store.member_for(profile_id, x_user_id)
    number = next(store.mail_numbers)
    store.mail[number] = {
        "job_id": number,
        "profile_id": profile_id,
        "week": data.week,
        "status": "queued",
        **select(member, ("name", "email", "location", "orientation")),
    }
    logger.info("digest queued job=%s", number)
    return {"job_id": number, "status": "queued"}


@app.get("/admin/digest-jobs")
def inspect_jobs():
    return {"jobs": [select(job, job_fields) for job in store.mail.values()]}


@app.post("/admin/digest-jobs/run")
def deliver():
    delivered = 0
    for job in store.mail.values():
        if job["status"] == "sent":
            continue
        subject = "Your weekly introductions - " + job["week"]
        body = (
            "Hi {}, introductions near {} for {} are ready for {}.".format(
                job["name"], job["location"], job["orientation"], job["week"]
            )
        )
        try:
            integrations.send_email(to=job["email"], subject=subject, body=body)
        except Exception:
            logger.warning("digest delivery failed job=%s", job["job_id"])
            raise HTTPException(503, "Delivery unavailable") from None
        job["status"] = "sent"
        delivered += 1
        logger.info("digest sent job=%s", job["job_id"])
    remaining = len([job for job in store.mail.values() if job["status"] == "queued"])
    return {"sent": delivered, "pending": remaining}
