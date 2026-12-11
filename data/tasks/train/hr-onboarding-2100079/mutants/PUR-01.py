import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
app.state.records = {}
app.state.preferences = {}
app.state.next_id = 1
log = logging.getLogger("app")


class InputError(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


@app.exception_handler(InputError)
async def input_error_handler(request, exc):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


def fail(status, message):
    raise InputError(status, message)


def owner(request):
    value = request.headers.get("X-User-Id")
    if not value:
        fail(400, "X-User-Id is required")
    return value


async def body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        fail(400, "invalid JSON")
    if not isinstance(value, dict):
        fail(400, "expected a JSON object")
    return value


def field(data, key, kind):
    value = data.get(key)
    if type(value) is not kind:
        fail(400, f"invalid {key}")
    return value


def record_for(request, record_id):
    user = owner(request)
    record = app.state.records.get(record_id)
    if record is None or record["owner"] != user:
        fail(404, "record not found")
    return record


@app.post("/me/onboarding")
async def create(request: Request):
    user = owner(request)
    data = await body(request)
    record = {
        key: field(data, key, str)
        for key in (
            "full_name",
            "ssn",
            "bank_account",
            "mailing_address",
            "work_email",
            "reminder_phone",
        )
    }
    stage = field(data, "stage", str)
    if stage not in ("draft", "submitted"):
        fail(400, "stage must be one of: draft, submitted")
    record["stage"] = stage
    record["owner"] = user
    record_id = app.state.next_id
    app.state.next_id += 1
    record["id"] = record_id
    app.state.records[record_id] = record
    log.info("onboarding created id=%s", record_id)
    return {"id": record_id}


@app.get("/me/onboarding/{record_id}")
async def get_onboarding(record_id: int, request: Request):
    record = record_for(request, record_id)
    log.info("onboarding viewed id=%s", record_id)
    return {
        key: record[key]
        for key in ("id", "full_name", "mailing_address", "stage")
    }


@app.put("/me/preferences")
async def preference(request: Request):
    user = owner(request)
    data = await body(request)
    choice = field(data, "partner_offers", bool)
    app.state.preferences[user] = choice
    log.info("partner preference updated")
    return {"partner_offers": choice}


@app.post("/me/onboarding/{record_id}/reminder")
async def reminder(record_id: int, request: Request):
    record = record_for(request, record_id)
    await body(request)
    if record["stage"] == "submitted":
        fail(400, "onboarding is submitted")
    integrations.send_sms(record["reminder_phone"], "Complete your onboarding forms")
    log.info("onboarding reminder sent id=%s", record_id)
    return {"sent": True}


@app.post("/admin/partner-offers")
async def offers(request: Request):
    data = await body(request)
    campaign = field(data, "campaign", str)
    if campaign not in ("welcome", "seasonal"):
        fail(400, "campaign must be one of: welcome, seasonal")
    sent = 0
    for record in app.state.records.values():
        if app.state.preferences.get(record["owner"]) is True:
            integrations.share_with_partner(
                "perks_co",
                {
                    "work_email": record["work_email"],
                    "reminder_phone": record["reminder_phone"],
                },
            )
            sent += 1
    integrations.track("partner_offers_run", {"campaign": campaign, "sent": sent})
    log.info("partner campaign completed sent=%s", sent)
    return {"sent": sent}
