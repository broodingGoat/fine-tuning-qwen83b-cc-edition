import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, Response

import integrations

app = FastAPI()
app.state.rsvps = {}
app.state.preferences = {}
app.state.next_id = 1
logger = logging.getLogger("app")

COLUMNS = {
    "guest_name": str,
    "email": str,
    "address": str,
    "dietary_needs": str,
    "reminder_phone": str,
    "attendance": str,
}


def failure(code, text):
    return JSONResponse(status_code=code, content={"error": text})


async def read_mapping(request):
    try:
        value = await request.json()
        if isinstance(value, dict):
            return value
    except (ValueError, UnicodeError):
        pass
    return None


def find_user_record(number, user):
    record = app.state.rsvps.get(number)
    if record is None or record["owner"] != user:
        return None
    return record


@app.post("/rsvps")
async def add_rsvp(request: Request, x_user_id: str = Header(default="")):
    payload = await read_mapping(request)
    if payload is None:
        return failure(400, "Invalid RSVP")
    for field, expected in COLUMNS.items():
        if type(payload.get(field)) is not expected:
            return failure(400, "Invalid RSVP")
    if payload["attendance"] not in {"yes", "no"}:
        return failure(400, "attendance must be one of: yes, no")

    number = app.state.next_id
    app.state.next_id = number + 1
    entry = {field: payload[field] for field in COLUMNS}
    entry["owner"] = x_user_id
    app.state.rsvps[number] = entry
    logger.info("Created wedding RSVP")
    return {"id": number}


@app.get("/me/rsvps")
def my_rsvps(x_user_id: str = Header(default="")):
    summaries = []
    for number, entry in app.state.rsvps.items():
        if entry["owner"] == x_user_id:
            summaries.append({
                "id": number,
                "guest_name": entry["guest_name"],
                "attendance": entry["attendance"],
            })
    return {"rsvps": summaries}


@app.get("/rsvps/{rid}")
def show_rsvp(rid: int, x_user_id: str = Header(default="")):
    entry = find_user_record(rid, x_user_id)
    if entry is None:
        return failure(404, "RSVP not found")
    result = {"id": rid}
    result.update({field: entry[field] for field in COLUMNS})
    return result


@app.delete("/rsvps/{rid}")
def remove_rsvp(rid: int, x_user_id: str = Header(default="")):
    if find_user_record(rid, x_user_id) is None:
        return failure(404, "RSVP not found")
    app.state.rsvps.pop(rid)
    logger.info("Removed wedding RSVP")
    return Response(status_code=204)


@app.put("/me/offers")
async def save_choice(request: Request, x_user_id: str = Header(default="")):
    payload = await read_mapping(request)
    if payload is None or type(payload.get("partner_offers")) is not bool:
        return failure(400, "Invalid offer preference")
    choice = payload["partner_offers"]
    app.state.preferences[x_user_id] = choice
    logger.info("Saved offer preference")
    return {"partner_offers": choice}


@app.get("/me/offers")
def show_choice(x_user_id: str = Header(default="")):
    return {"partner_offers": app.state.preferences.get(x_user_id)}


@app.post("/rsvps/{rid}/reminder")
async def send_reminder(rid: int, request: Request, x_user_id: str = Header(default="")):
    payload = await read_mapping(request)
    if payload is None:
        return failure(400, "Invalid reminder request")
    entry = find_user_record(rid, x_user_id)
    if entry is None:
        return failure(404, "RSVP not found")
    if entry["attendance"] != "yes":
        return failure(409, "RSVP is not attending")
    integrations.send_sms(entry["reminder_phone"], "Your wedding RSVP reminder")
    logger.info("Sent wedding RSVP reminder")
    return {"sent": True}


@app.post("/admin/florist-offers")
async def florist_dispatch(request: Request):
    payload = await read_mapping(request)
    if payload is None:
        return failure(400, "Invalid dispatch request")
    recipients = [
        entry["email"]
        for entry in app.state.rsvps.values()
        if entry["attendance"] == "yes"
        and app.state.preferences.get(entry["owner"]) is True
    ]
    for email in recipients:
        integrations.share_with_partner("florist", {"email": email})
    logger.info("Completed florist dispatch")
    return {"sent": len(recipients)}
