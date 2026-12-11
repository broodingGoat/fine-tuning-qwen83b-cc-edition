import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")
rows = {}
choices = {}
sequence = iter(range(1, 1000000000))


def fail(status, text):
    return JSONResponse({"error": text}, status_code=status)


async def json_object(request):
    try:
        result = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return result if isinstance(result, dict) else None


def owner_or_error(user):
    if not user:
        return fail(422, "X-User-Id required")
    return None


def owned(application_id, user):
    entry = rows.get(application_id)
    return entry if entry is not None and entry["user"] == user else None


@app.post("/applications")
async def new_application(request: Request, x_user_id: str | None = Header(None)):
    if (problem := owner_or_error(x_user_id)) is not None:
        return problem
    values = await json_object(request)
    if values is None:
        return fail(422, "Invalid application fields")
    strings = ("name", "email", "reminder_phone")
    valid = (
        all(type(values.get(field)) is str for field in strings)
        and type(values.get("annual_income")) is int
        and type(values.get("prior_addresses")) is list
        and all(type(address) is str for address in values["prior_addresses"])
    )
    if not valid:
        return fail(422, "Invalid application fields")
    number = next(sequence)
    rows[number] = {
        "user": x_user_id,
        "details": {field: values[field] for field in
                    (*strings, "annual_income", "prior_addresses")},
        "state": "draft",
    }
    logger.info("created application %d", number)
    return {"id": number}


@app.get("/applications/{application_id}")
async def show_application(application_id: int, x_user_id: str | None = Header(None)):
    if (problem := owner_or_error(x_user_id)) is not None:
        return problem
    entry = owned(application_id, x_user_id)
    if entry is None:
        return fail(404, "Application not found")
    logger.info("viewed application %d", application_id)
    return {"id": application_id, **entry["details"], "status": entry["state"]}


@app.put("/applications/{application_id}/status")
async def change_status(application_id: int, request: Request,
                        x_user_id: str | None = Header(None)):
    if (problem := owner_or_error(x_user_id)) is not None:
        return problem
    entry = owned(application_id, x_user_id)
    if entry is None:
        return fail(404, "Application not found")
    values = await json_object(request)
    status = values.get("status") if values is not None else None
    if type(status) is not str:
        return fail(422, "Invalid status")
    if status not in ("draft", "submitted"):
        return fail(400, "status must be one of: draft, submitted")
    if entry["state"] == "submitted":
        return fail(409, "Application already submitted")
    entry["state"] = status
    logger.info("changed application status %d", application_id)
    return {"id": application_id, "status": status}


@app.put("/me/preferences")
async def choose_offers(request: Request, x_user_id: str | None = Header(None)):
    if (problem := owner_or_error(x_user_id)) is not None:
        return problem
    values = await json_object(request)
    choice = values.get("partner_offers") if values is not None else None
    if type(choice) is not bool:
        return fail(422, "Invalid preference")
    choices[x_user_id] = choice
    logger.info("updated offer preference")
    return {"partner_offers": choice}


@app.get("/me/preferences")
async def show_choice(x_user_id: str | None = Header(None)):
    if (problem := owner_or_error(x_user_id)) is not None:
        return problem
    return {"partner_offers": choices.get(x_user_id, False)}


@app.post("/admin/partner-offers")
async def send_offer_cards(request: Request):
    values = await json_object(request)
    partner = values.get("partner") if values is not None else None
    if type(partner) is not str:
        return fail(422, "Invalid partner")
    sent = 0
    for entry in rows.values():
        if entry["state"] != "submitted" or choices.get(entry["user"]) is not True:
            continue
        contact = entry["details"]
        integrations.share_with_partner(
            partner, {"name": contact["name"], "email": contact["email"]}
        )
        sent += 1
    logger.info("completed offer job count=%d", sent)
    return {"sent": sent}
