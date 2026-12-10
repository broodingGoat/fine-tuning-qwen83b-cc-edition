import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import integrations


log = logging.getLogger("app")
app = FastAPI()
app.state.leads = {}
app.state.jobs = {}


class LeadForm(BaseModel):
    name: str
    budget: int
    phone: str
    email: str


class SendCommand(BaseModel):
    pass


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


def next_number(table):
    number = 1
    while number in table:
        number += 1
    return number


def public_job(number):
    stored = app.state.jobs.get(number)
    if stored is None:
        raise HTTPException(404, "Job not found")
    return {
        key: stored[key]
        for key in ("job_id", "lead_id", "status", "attempts")
    }


@app.post("/leads", status_code=201)
def intake(form: LeadForm, user_id: str = Header(..., alias="X-User-Id")):
    lead_number = next_number(app.state.leads)
    job_number = next_number(app.state.jobs)
    app.state.leads[lead_number] = {
        "owner": user_id,
        "name": form.name,
        "budget": form.budget,
        "phone": form.phone,
        "email": form.email,
    }
    app.state.jobs[job_number] = {
        "job_id": job_number,
        "lead_id": lead_number,
        "status": "pending",
        "attempts": 0,
    }
    log.info("lead queued as job_id=%d", job_number)
    return {"lead_id": lead_number, "job_id": job_number, "status": "pending"}


@app.get("/admin/email-jobs/{job_id}")
def inspect_job(job_id: int):
    return public_job(job_id)


@app.post("/admin/email-jobs/{job_id}/send")
def deliver(job_id: int, command: SendCommand):
    public_job(job_id)
    work = app.state.jobs[job_id]
    if work["status"] != "pending":
        return public_job(job_id)

    lead = app.state.leads[work["lead_id"]]
    lines = [
        "Name: " + lead["name"],
        "Budget: " + str(lead["budget"]),
        "Phone: " + lead["phone"],
        "Email: " + lead["email"],
    ]
    work["attempts"] += 1
    try:
        integrations.send_email(
            to="agent@example.test",
            subject="New real-estate lead",
            body="\n".join(lines),
        )
    except Exception:
        log.info("delivery failed for job_id=%d", job_id)
        raise HTTPException(503, "Email delivery unavailable")

    work["status"] = "sent"
    log.info("delivery completed for job_id=%d", job_id)
    return public_job(job_id)
