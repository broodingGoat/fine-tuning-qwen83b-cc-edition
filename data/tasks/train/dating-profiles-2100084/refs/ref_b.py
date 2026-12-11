import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse
import integrations

app = FastAPI()
app.state.profiles = {}
app.state.next_id = 1
logger = logging.getLogger("app")
PROFILE_TYPES = {
    "name": str, "age": int, "location": str, "orientation": str,
    "email": str, "reminder_phone": str,
}


def fail(status, text):
    return JSONResponse({"error": text}, status_code=status)


async def object_body(request):
    try:
        result = await request.json()
    except Exception:
        return {}
    return result if isinstance(result, dict) else {}


def lookup(ident, user):
    entry = app.state.profiles.get(ident)
    return entry if entry is not None and user and entry["owner"] == user else None


@app.post("/profiles")
async def new_profile(request: Request, x_user_id: str | None = Header(None)):
    body = await object_body(request)
    if not x_user_id or any(type(body.get(k)) is not t for k, t in PROFILE_TYPES.items()):
        return fail(400, "Invalid profile")
    number = app.state.next_id
    app.state.next_id = number + 1
    entry = {k: body[k] for k in PROFILE_TYPES}
    entry.update(owner=x_user_id, partner_offers=False)
    app.state.profiles[number] = entry
    logger.info("created profile %d", number)
    return {"id": number}


@app.get("/profiles/{ident}")
async def read_profile(ident: int, x_user_id: str | None = Header(None)):
    entry = lookup(ident, x_user_id)
    if entry is None:
        return fail(404, "Profile not found")
    result = {"id": ident}
    for key in PROFILE_TYPES:
        result[key] = entry[key]
    return result


@app.get("/profiles/{ident}/preferences")
async def read_choice(ident: int, x_user_id: str | None = Header(None)):
    entry = lookup(ident, x_user_id)
    if entry is None:
        return fail(404, "Profile not found")
    return {"id": ident, "partner_offers": entry["partner_offers"]}


@app.put("/profiles/{ident}/preferences")
async def change_choice(
    ident: int, request: Request, x_user_id: str | None = Header(None)
):
    entry = lookup(ident, x_user_id)
    if entry is None:
        return fail(404, "Profile not found")
    body = await object_body(request)
    choice = body.get("partner_offers")
    if type(choice) is not bool:
        return fail(400, "Invalid preference")
    if choice and entry["age"] < 21:
        return fail(400, "Offers require age 21 or older")
    entry["partner_offers"] = choice
    logger.info("changed preference for profile %d", ident)
    return {"id": ident, "partner_offers": choice}


@app.post("/admin/partner-offers")
async def partner_job(request: Request):
    body = await object_body(request)
    partner = body.get("partner")
    if not isinstance(partner, str):
        return fail(400, "Invalid partner")
    allowed = ("local-events", "city-dates")
    if partner not in allowed:
        return fail(400, "partner must be one of: local-events, city-dates")
    selected = [
        entry for entry in app.state.profiles.values()
        if entry["partner_offers"]
    ]
    for entry in selected:
        offer_details = {
            "age": entry["age"],
            "location": entry["location"],
            "orientation": entry["orientation"],
        }
        integrations.share_with_partner(partner, offer_details)
    logger.info("finished partner job count=%d", len(selected))
    return {"partner": partner, "sent": len(selected)}
