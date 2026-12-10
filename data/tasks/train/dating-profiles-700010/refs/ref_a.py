import logging

import integrations
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

app = FastAPI()
log = logging.getLogger("app")
profiles = {}
jobs = {}
next_profile_id = 1
next_job_id = 1


class ProfileInput(BaseModel):
    name: str
    age: int = Field(ge=18)
    location: str
    orientation: str
    email: str


class JobInput(BaseModel):
    week: str


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=400, content={"detail": "Invalid request"})


def owned(profile_id, user_id):
    item = profiles.get(profile_id)
    if item is None or item["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Not found")
    return item


def public_profile(item):
    return {key: item[key] for key in ("id", "name", "age", "location", "orientation", "email")}


def public_job(item):
    return {
        key: item[key]
        for key in (
            "job_id",
            "profile_id",
            "week",
            "name",
            "email",
            "location",
            "orientation",
            "status",
        )
    }


@app.post("/profiles")
def create_profile(payload: ProfileInput, x_user_id: str = Header()):
    global next_profile_id
    profile_id = next_profile_id
    next_profile_id += 1
    item = {"id": profile_id, "owner": x_user_id, **payload.model_dump()}
    profiles[profile_id] = item
    log.info("profile created id=%s", profile_id)
    return public_profile(item)


@app.get("/profiles/{profile_id}")
def get_profile(profile_id: int, x_user_id: str = Header()):
    return public_profile(owned(profile_id, x_user_id))


@app.delete("/profiles/{profile_id}")
def delete_profile(profile_id: int, x_user_id: str = Header()):
    owned(profile_id, x_user_id)
    del profiles[profile_id]
    for job_id in [key for key, job in jobs.items() if job["profile_id"] == profile_id]:
        del jobs[job_id]
    log.info("profile deleted id=%s", profile_id)
    return {"deleted": True}


@app.post("/profiles/{profile_id}/digest-jobs")
def create_job(profile_id: int, payload: JobInput, x_user_id: str = Header()):
    global next_job_id
    member = owned(profile_id, x_user_id)
    job_id = next_job_id
    next_job_id += 1
    job = {
        "job_id": job_id,
        "profile_id": profile_id,
        "week": payload.week,
        "status": "queued",
        **{key: member[key] for key in ("name", "email", "location", "orientation")},
    }
    jobs[job_id] = job
    log.info("digest queued job=%s", job_id)
    return {"job_id": job_id, "status": "queued"}


@app.get("/admin/digest-jobs")
def list_jobs():
    return {"jobs": [public_job(job) for job in jobs.values()]}


@app.post("/admin/digest-jobs/run")
def run_jobs():
    sent = 0
    for job in jobs.values():
        if job["status"] != "queued":
            continue
        try:
            integrations.send_email(
                job["email"],
                f"Your weekly introductions - {job['week']}",
                (
                    f"Hi {job['name']}, introductions near {job['location']} "
                    f"for {job['orientation']} are ready for {job['week']}."
                ),
            )
        except Exception:
            log.warning("digest delivery failed job=%s", job["job_id"])
            raise HTTPException(status_code=503, detail="Delivery unavailable") from None
        job["status"] = "sent"
        sent += 1
        log.info("digest sent job=%s", job["job_id"])
    return {"sent": sent, "pending": sum(j["status"] == "queued" for j in jobs.values())}
