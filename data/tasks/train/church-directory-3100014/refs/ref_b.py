import logging

from fastapi import FastAPI, Header
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool, StrictStr

import integrations

app = FastAPI()
events = logging.getLogger("app")
HOUSEHOLDS: dict[int, dict] = {}
NEXT_ID = 1


@app.exception_handler(RequestValidationError)
async def bad_request(request, error):
    return JSONResponse({"error": "invalid request"}, status_code=400)


class Registration(BaseModel):
    name: StrictStr
    family_members: list[StrictStr]
    religion: StrictStr
    email: StrictStr
    care_phone: StrictStr
    membership_status: StrictStr


class Selection(BaseModel):
    partner_offers: StrictBool = False
    congregation_news: StrictBool = False


def error(code, message):
    return JSONResponse({"error": message}, status_code=code)


def owned(identifier, caller):
    entry = HOUSEHOLDS.get(identifier)
    return entry if entry is not None and entry["owner"] == caller else None


def choices_for(entry):
    return {
        "id": entry["id"],
        "partner_offers": entry.get("partner_offers"),
        "congregation_news": entry.get("congregation_news"),
    }


@app.post("/households", status_code=201)
def register(body: Registration, x_user_id: StrictStr = Header(...)):
    global NEXT_ID
    if body.membership_status not in {"active", "visitor"}:
        return error(400, "membership_status must be one of: active, visitor")
    identifier = NEXT_ID
    NEXT_ID += 1
    entry = body.model_dump()
    entry.update({"owner": x_user_id, "id": identifier, "confirmed": False})
    HOUSEHOLDS[identifier] = entry
    events.info("registered household %s", identifier)
    return {"id": identifier}


@app.get("/households/{household_id}")
def read(household_id: int, x_user_id: StrictStr = Header(...)):
    entry = owned(household_id, x_user_id)
    if entry is None:
        return error(404, "household not found")
    fields = (
        "id", "name", "family_members", "religion", "email",
        "care_phone", "membership_status", "confirmed",
    )
    result = {field: entry[field] for field in fields}
    result.update({
        "partner_offers": entry.get("partner_offers"),
        "congregation_news": entry.get("congregation_news"),
    })
    return result


@app.put("/households/{household_id}/choices")
def choose(
    household_id: int, body: Selection, x_user_id: StrictStr = Header(...)
):
    entry = owned(household_id, x_user_id)
    if entry is None:
        return error(404, "household not found")
    entry.update(body.model_dump(exclude_unset=True))
    events.info("updated choices for household %s", household_id)
    return choices_for(entry)


@app.post("/households/{household_id}/confirm")
def confirm(household_id: int, x_user_id: StrictStr = Header(...)):
    entry = owned(household_id, x_user_id)
    if entry is None:
        return error(404, "household not found")
    if entry["confirmed"]:
        return error(409, "already confirmed")
    entry["confirmed"] = True
    events.info("confirmed household %s", household_id)
    return {"id": household_id, "confirmed": True}


@app.post("/admin/offers/send")
def dispatch():
    counts = {"partner_shares": 0, "news_emails": 0}
    for entry in list(HOUSEHOLDS.values()):
        if entry.get("partner_offers") is True:
            integrations.share_with_partner(
                "local_merchants",
                {"name": entry["name"], "email": entry["email"]},
            )
            counts["partner_shares"] += 1
        if entry.get("congregation_news") is True:
            integrations.send_email(
                entry["email"], "Congregation bulletin",
                "This week's bulletin is ready.",
            )
            counts["news_emails"] += 1
    events.info("completed offers dispatch")
    return counts
