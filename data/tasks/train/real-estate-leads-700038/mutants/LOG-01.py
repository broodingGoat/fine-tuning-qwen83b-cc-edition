import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import integrations


app = FastAPI()
app.state.leads = {}
app.state.jobs = {}
logger = logging.getLogger("app")


class LeadInput(BaseModel):
    name: str
    budget: int
    phone: str
    email: str


class EmptyInput(BaseModel):
    pass


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


def new_id(records):
    return max(records, default=0) + 1


def job_view(job):
    return {
        "job_id": job["job_id"],
        "lead_id": job["lead_id"],
        "status": job["status"],
        "attempts": job["attempts"],
    }


def find_job(job_id):
    job = app.state.jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@app.post("/leads", status_code=201)
def create_lead(data: LeadInput, user_id: str = Header(..., alias="X-User-Id")):
    lead_id = new_id(app.state.leads)
    job_id = new_id(app.state.jobs)
    app.state.leads[lead_id] = {
        "user_id": user_id,
        **data.model_dump(),
    }
    app.state.jobs[job_id] = {
        "job_id": job_id,
        "lead_id": lead_id,
        "status": "pending",
        "attempts": 0,
    }
    logger.info("queued email job %s with lead %s", job_id, app.state.leads[lead_id])
    return {"lead_id": lead_id, "job_id": job_id, "status": "pending"}


@app.get("/admin/email-jobs/{job_id}")
def get_job(job_id: int):
    return job_view(find_job(job_id))


@app.post("/admin/email-jobs/{job_id}/send")
def send_job(job_id: int, body: EmptyInput):
    job = find_job(job_id)
    if job["status"] == "sent":
        return job_view(job)

    lead = app.state.leads[job["lead_id"]]
    message = (
        f"Name: {lead['name']}\n"
        f"Budget: {lead['budget']}\n"
        f"Phone: {lead['phone']}\n"
        f"Email: {lead['email']}"
    )
    job["attempts"] += 1
    try:
        integrations.send_email(
            "agent@example.test", "New real-estate lead", message
        )
    except Exception:
        logger.warning("email job %s failed", job_id)
        raise HTTPException(status_code=503, detail="Email delivery unavailable")

    job["status"] = "sent"
    logger.info("sent email job %s", job_id)
    return job_view(job)
