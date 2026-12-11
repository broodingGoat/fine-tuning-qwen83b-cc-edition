import logging

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
app.state.records = {}
app.state.preferences = {}
app.state.next_id = 1
events = logging.getLogger("app")

FORM_FIELDS = (
    "full_name",
    "ssn",
    "bank_account",
    "mailing_address",
    "work_email",
    "reminder_phone",
)


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})


def error(status, description):
    raise HTTPException(status_code=status, detail=description)


def current_user(request):
    user_id = request.headers.get("X-User-Id")
    if user_id is None or not user_id.strip():
        error(400, "X-User-Id is required")
    return user_id


async def json_object(request):
    try:
        result = await request.json()
    except Exception:
        error(400, "invalid JSON")
    if type(result) is not dict:
        error(400, "expected a JSON object")
    return result


def require(data, specifications):
    result = {}
    for name, expected_type in specifications.items():
        if name not in data or type(data[name]) is not expected_type:
            error(400, f"invalid {name}")
        result[name] = data[name]
    return result


def choice(value, name, allowed):
    if value not in allowed:
        error(400, f"{name} must be one of: {', '.join(allowed)}")
    return value


def owned_record(record_id, request):
    user_id = current_user(request)
    found = app.state.records.get(record_id)
    if found is None or found["owner"] != user_id:
        error(404, "record not found")
    return found


@app.post("/me/onboarding")
async def add_form(request: Request):
    user_id = current_user(request)
    incoming = await json_object(request)
    values = require(incoming, {name: str for name in FORM_FIELDS})
    values.update(require(incoming, {"stage": str}))
    choice(values["stage"], "stage", ("draft", "submitted"))

    new_id = app.state.next_id
    app.state.next_id = new_id + 1
    app.state.records[new_id] = {"id": new_id, "owner": user_id, **values}
    events.info("created onboarding form %d", new_id)
    return {"id": new_id}


@app.get("/me/onboarding/{record_id}")
async def form_summary(record_id: int, request: Request):
    saved = owned_record(record_id, request)
    events.info("read onboarding form %d", record_id)
    return {
        "id": saved["id"],
        "full_name": saved["full_name"],
        "mailing_address": saved["mailing_address"],
        "stage": saved["stage"],
    }


@app.put("/me/preferences")
async def set_offers(request: Request):
    user_id = current_user(request)
    incoming = await json_object(request)
    selected = require(incoming, {"partner_offers": bool})["partner_offers"]
    app.state.preferences[user_id] = selected
    events.info("updated offers preference")
    return {"partner_offers": selected}


@app.post("/me/onboarding/{record_id}/reminder")
async def send_reminder(record_id: int, request: Request):
    saved = owned_record(record_id, request)
    await json_object(request)
    if saved["stage"] != "draft":
        error(400, "onboarding is submitted")
    integrations.send_sms(
        phone=saved["reminder_phone"], text="Complete your onboarding forms"
    )
    events.info("sent onboarding reminder for form %d", record_id)
    return {"sent": True}


@app.post("/admin/partner-offers")
async def run_offers(request: Request):
    incoming = await json_object(request)
    campaign = require(incoming, {"campaign": str})["campaign"]
    choice(campaign, "campaign", ("welcome", "seasonal"))

    recipients = [
        saved["work_email"]
        for saved in app.state.records.values()
        if app.state.preferences.get(saved["owner"], False) is True
    ]
    for address in recipients:
        integrations.share_with_partner(
            partner="perks_co", data={"work_email": address}
        )
    total = len(recipients)
    integrations.track(
        event="partner_offers_run", properties={"campaign": campaign, "sent": total}
    )
    events.info("ran partner campaign; sent=%d", total)
    return {"sent": total}
