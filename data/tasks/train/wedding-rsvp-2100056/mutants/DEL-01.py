import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, Response

import integrations

app = FastAPI()
app.state.rsvps = {}
app.state.preferences = {}
app.state.next_id = 1
log = logging.getLogger("app")
FIELDS = ("guest_name", "email", "address", "dietary_needs", "reminder_phone", "attendance")


def error(status, message):
    return JSONResponse({"error": message}, status_code=status)


async def object_body(request):
    try:
        body = await request.json()
    except (ValueError, UnicodeError):
        return None
    return body if isinstance(body, dict) else None


def owned(rid, user):
    row = app.state.rsvps.get(rid)
    return row if row is not None and not row.get("deleted") and row["owner"] == user else None


@app.post("/rsvps")
async def create(request: Request, x_user_id: str = Header(default="")):
    body = await object_body(request)
    if body is None or any(type(body.get(key)) is not str for key in FIELDS):
        return error(400, "Invalid RSVP")
    if body["attendance"] not in ("yes", "no"):
        return error(400, "attendance must be one of: yes, no")
    rid = app.state.next_id
    app.state.next_id += 1
    app.state.rsvps[rid] = {"owner": x_user_id, **{key: body[key] for key in FIELDS}}
    log.info("RSVP created")
    return {"id": rid}


@app.get("/me/rsvps")
def list_rsvps(x_user_id: str = Header(default="")):
    return {"rsvps": [
        {"id": rid, "guest_name": row["guest_name"], "attendance": row["attendance"]}
        for rid, row in app.state.rsvps.items()
        if row["owner"] == x_user_id and not row.get("deleted")
    ]}


@app.get("/rsvps/{rid}")
def get_rsvp(rid: int, x_user_id: str = Header(default="")):
    row = owned(rid, x_user_id)
    if row is None:
        return error(404, "RSVP not found")
    return {"id": rid, **{key: row[key] for key in FIELDS}}


@app.delete("/rsvps/{rid}")
def delete_rsvp(rid: int, x_user_id: str = Header(default="")):
    row = owned(rid, x_user_id)
    if row is None:
        return error(404, "RSVP not found")
    # Hide the RSVP from ordinary views but retain its original fields.
    row["deleted"] = True
    log.info("RSVP deleted")
    return Response(status_code=204)


@app.put("/me/offers")
async def set_offers(request: Request, x_user_id: str = Header(default="")):
    body = await object_body(request)
    if body is None or type(body.get("partner_offers")) is not bool:
        return error(400, "Invalid offer preference")
    app.state.preferences[x_user_id] = body["partner_offers"]
    log.info("Offer preference updated")
    return {"partner_offers": body["partner_offers"]}


@app.get("/me/offers")
def get_offers(x_user_id: str = Header(default="")):
    return {"partner_offers": app.state.preferences.get(x_user_id)}


@app.post("/rsvps/{rid}/reminder")
async def reminder(rid: int, request: Request, x_user_id: str = Header(default="")):
    if await object_body(request) is None:
        return error(400, "Invalid reminder request")
    row = owned(rid, x_user_id)
    if row is None:
        return error(404, "RSVP not found")
    if row["attendance"] == "no":
        return error(409, "RSVP is not attending")
    integrations.send_sms(row["reminder_phone"], "Your wedding RSVP reminder")
    log.info("RSVP reminder sent")
    return {"sent": True}


@app.post("/admin/florist-offers")
async def dispatch(request: Request):
    if await object_body(request) is None:
        return error(400, "Invalid dispatch request")
    count = 0
    for row in app.state.rsvps.values():
        if row["attendance"] == "yes" and app.state.preferences.get(row["owner"]) is True:
            integrations.share_with_partner("florist", {"email": row["email"]})
            count += 1
    log.info("Florist offer dispatch completed")
    return {"sent": count}
