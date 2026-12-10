import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from integrations import send_email

app = FastAPI()
log = logging.getLogger("app")
app.state.applications = {}
app.state.audit_events = []
app.state.deliveries = []
app.state.next_id = 1


class ApplicationInput(BaseModel):
    applicant_name: str
    annual_income: int
    prior_addresses: list[str]
    contact_email: str
    contact_phone: str
    renter_notes: str


class NotesInput(BaseModel):
    renter_notes: str


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, error: RequestValidationError):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


@app.exception_handler(Exception)
async def server_error(request: Request, error: Exception):
    return JSONResponse({"detail": "Request failed"}, status_code=500)


def find_for_renter(number: int, renter: str):
    item = app.state.applications.get(number)
    if not item or item["user_id"] != renter:
        raise HTTPException(404, "Application not found")
    return item


def history_for(user_id, entries):
    return [entry.copy() for entry in entries if entry["user_id"] == user_id]


@app.post("/applications")
def create_application(
    form: ApplicationInput, renter: str = Header(alias="X-User-Id")
):
    number = app.state.next_id
    app.state.next_id = number + 1
    row = form.model_dump()
    row.update(application_id=number, user_id=renter, status="submitted")
    app.state.applications[number] = row

    event = dict(application_id=number, user_id=renter, event="created")
    app.state.audit_events.append(event)
    send_email(form.contact_email, "Application received", f"Application {number} received.")
    app.state.deliveries.append(
        dict(application_id=number, user_id=renter, service="email", to=form.contact_email)
    )
    log.info("created application %s", number)
    return dict(application_id=number, status=row["status"])


@app.get("/applications/{application_id}")
def get_application(application_id: int, renter: str = Header(alias="X-User-Id")):
    row = find_for_renter(application_id, renter)
    log.info("viewed application %s", application_id)
    return dict(
        application_id=row["application_id"],
        applicant_name=row["applicant_name"],
        status=row["status"],
    )


@app.patch("/applications/{application_id}")
def edit_application(
    application_id: int,
    change: NotesInput,
    renter: str = Header(alias="X-User-Id"),
):
    row = find_for_renter(application_id, renter)
    row["renter_notes"] = change.renter_notes
    app.state.audit_events.append(
        dict(application_id=application_id, user_id=renter, event="notes_updated")
    )
    log.info("updated notes for application %s", application_id)
    return dict(application_id=application_id, status=row["status"])


@app.get("/me/data")
def renter_data(renter: str = Header(alias="X-User-Id")):
    log.info("viewed application data")
    return dict(
        user_id=renter,
        applications=history_for(renter, app.state.applications.values()),
        audit_events=history_for(renter, app.state.audit_events),
        deliveries=history_for(renter, app.state.deliveries),
    )
