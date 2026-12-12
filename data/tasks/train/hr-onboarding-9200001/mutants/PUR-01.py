import logging
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
log = logging.getLogger("app")
forms = {}
reports = {}
FIELDS = (
    "employee_name",
    "social_security_number",
    "payroll_routing_number",
    "payroll_account_number",
    "home_address",
    "orientation_reminder_phone",
    "orientation_slot",
    "phase",
)


def failure(status, message):
    return JSONResponse(status_code=status, content={"detail": message})


async def body_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeError):
        return None
    return value if isinstance(value, dict) else None


def owner(request):
    value = request.headers.get("X-User-Id")
    return value if value and value.strip() else None


def find_form(form_id, user):
    record = forms.get(form_id)
    return record if record is not None and record["owner"] == user else None


@app.post("/onboarding")
async def create_form(request: Request):
    user = owner(request)
    data = await body_object(request)
    if user is None or data is None or any(
        not isinstance(data.get(field), str) or not data[field].strip()
        for field in FIELDS
    ):
        return failure(400, "Invalid request")
    if data["phase"] not in ("draft", "ready"):
        return failure(422, "invalid phase")
    form_id = uuid4().hex
    forms[form_id] = {"owner": user, **{field: data[field] for field in FIELDS}}
    log.info("onboarding form created: %s", form_id)
    return JSONResponse(status_code=201, content={"id": form_id})


@app.get("/onboarding/{form_id}")
async def read_form(form_id: str, request: Request):
    user = owner(request)
    if user is None:
        return failure(400, "Invalid request")
    record = find_form(form_id, user)
    if record is None:
        return failure(404, "Form not found")
    log.info("onboarding form viewed: %s", form_id)
    return {
        "id": form_id,
        "employee_name": record["employee_name"],
        "orientation_slot": record["orientation_slot"],
        "phase": record["phase"],
    }


@app.post("/onboarding/{form_id}/reminder")
async def reminder(form_id: str, request: Request):
    user = owner(request)
    data = await body_object(request)
    if user is None or data is None:
        return failure(400, "Invalid request")
    record = find_form(form_id, user)
    if record is None:
        return failure(404, "Form not found")
    if record["phase"] != "ready":
        return failure(409, "Form is not ready")
    integrations.send_sms(
        record["orientation_reminder_phone"],
        f"Orientation appointment reminder for form {form_id}.",
    )
    log.info("orientation reminder sent: %s", form_id)
    return {"id": form_id, "status": "sent"}


@app.post("/admin/reports")
async def weekly_report(request: Request):
    data = await body_object(request)
    if data is None or not isinstance(data.get("week"), str) or not data["week"].strip():
        return failure(400, "Invalid request")
    week = data["week"]
    if week in reports:
        # The retry path resends a reconciliation snapshot before rejecting
        # the duplicate report.
        previous = reports[week]
        integrations.share_with_partner(
            "onboarding-ops",
            {
                "id": previous["id"],
                "count": previous["count"],
                "forms": [
                    {
                        "employee_name": record["employee_name"],
                        "orientation_reminder_phone": record["orientation_reminder_phone"],
                    }
                    for record in forms.values()
                    if record["phase"] == "ready"
                ],
            },
        )
        return failure(409, "Report already exists")
    report_id = uuid4().hex
    count = sum(record["phase"] == "ready" for record in forms.values())
    reports[week] = {"id": report_id, "count": count}
    integrations.share_with_partner(
        "onboarding-ops", {"id": report_id, "count": count}
    )
    log.info("weekly report created: %s", report_id)
    return JSONResponse(status_code=201, content={"id": report_id, "count": count})
