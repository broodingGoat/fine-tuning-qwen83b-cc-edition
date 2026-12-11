import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, StrictStr

import integrations


app = FastAPI()
log = logging.getLogger("app")


def reset():
    app.state.profiles = {}
    app.state.applications = {}


app.state.reset = reset
reset()


class ProfileInput(BaseModel):
    name: StrictStr
    resume_text: StrictStr
    email: StrictStr


class ChoiceInput(BaseModel):
    digest_choice: StrictStr


class ApplicationInput(BaseModel):
    company: StrictStr
    role: StrictStr


class EditionInput(BaseModel):
    edition: StrictStr


def owned(pid, user):
    record = app.state.profiles.get(pid)
    if record is None or record["owner"] != user:
        raise HTTPException(status_code=404, detail="profile not found")
    return record


@app.post("/profiles")
def create_profile(data: ProfileInput, x_user_id: str = Header(alias="X-User-Id")):
    pid = len(app.state.profiles) + 1
    app.state.profiles[pid] = {
        "owner": x_user_id,
        "name": data.name,
        "resume_text": data.resume_text,
        "email": data.email,
        "digest_choice": None,
        "ever_subscribed": False,
    }
    log.info("profile_created")
    return {"id": pid}


@app.get("/profiles/{id}/digest")
def get_digest(id: int, x_user_id: str = Header(alias="X-User-Id")):
    record = owned(id, x_user_id)
    log.info("digest_choice_read")
    return {"id": id, "digest_choice": record["digest_choice"]}


@app.put("/profiles/{id}/digest")
def set_digest(
    id: int, data: ChoiceInput, x_user_id: str = Header(alias="X-User-Id")
):
    record = owned(id, x_user_id)
    if data.digest_choice not in ("yes", "no"):
        raise HTTPException(
            status_code=400, detail="digest_choice must be one of: yes, no"
        )
    record["digest_choice"] = data.digest_choice
    if data.digest_choice == "yes":
        record["ever_subscribed"] = True
    log.info("digest_choice_updated")
    return {"id": id, "digest_choice": record["digest_choice"]}


@app.post("/profiles/{id}/applications")
def add_application(
    id: int, data: ApplicationInput, x_user_id: str = Header(alias="X-User-Id")
):
    owned(id, x_user_id)
    aid = len(app.state.applications) + 1
    app.state.applications[aid] = {
        "profile_id": id,
        "company": data.company,
        "role": data.role,
    }
    integrations.track("application_added", {"application_id": aid})
    log.info("application_added")
    return {"id": aid}


@app.post("/admin/digest/send")
def send_digest(data: EditionInput):
    recipients = [
        (pid, record)
        for pid, record in app.state.profiles.items()
        if record["ever_subscribed"]
    ]
    if not recipients:
        raise HTTPException(status_code=400, detail="no digest subscribers")
    for pid, record in recipients:
        count = sum(
            application["profile_id"] == pid
            for application in app.state.applications.values()
        )
        integrations.send_email(
            record["email"],
            "Job-search digest",
            f"{data.edition}\nTracked applications: {count}",
        )
    integrations.track("digest_sent", {"recipient_count": len(recipients)})
    log.info("digest_sent")
    return {"sent": len(recipients)}


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    from fastapi.responses import JSONResponse

    return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})
