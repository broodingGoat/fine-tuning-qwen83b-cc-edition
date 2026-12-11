import logging

import integrations
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
app.state.members = {}
app.state.next_id = 1
logger = logging.getLogger("app")

FIELDS = (
    "user_id", "name", "family_members", "religion", "offer_email",
    "gathering_reminder_phone", "directory_visibility",
)


def failure(code, reason):
    return JSONResponse({"error": reason}, status_code=code)


async def object_body(request):
    try:
        body = await request.json()
        return body if type(body) is dict else None
    except (ValueError, UnicodeError):
        return None


def nonempty_string(value):
    return type(value) is str and len(value) > 0


def member_for(header):
    for entry in app.state.members.values():
        if entry["user_id"] == header:
            return entry
    return None


@app.post("/admin/members")
async def add(request: Request):
    body = await object_body(request)
    if body is None:
        return failure(422, "invalid input")
    ordinary = (field for field in FIELDS if field != "family_members")
    if any(not nonempty_string(body.get(field)) for field in ordinary):
        return failure(422, "invalid input")
    relatives = body.get("family_members")
    if type(relatives) is not list or any(
        not nonempty_string(person) for person in relatives
    ):
        return failure(422, "invalid input")
    if body["directory_visibility"] not in {"listed", "unlisted"}:
        return failure(422, "invalid directory_visibility")

    number = app.state.next_id
    app.state.next_id = number + 1
    entry = {field: body[field] for field in FIELDS}
    entry.update(id=number, partner_offers=None)
    app.state.members[number] = entry
    logger.info("directory entry added")
    return {"id": number}


@app.get("/me/card")
async def view(x_user_id: str | None = Header(default=None)):
    if not nonempty_string(x_user_id):
        return failure(422, "missing user")
    entry = member_for(x_user_id)
    if entry is None:
        return failure(404, "not found")
    logger.info("directory card opened")
    return {
        "id": entry["id"],
        "name": entry["name"],
        "religion": entry["religion"],
    }


@app.put("/me/preferences")
async def set_preference(
    request: Request, x_user_id: str | None = Header(default=None)
):
    if not nonempty_string(x_user_id):
        return failure(422, "missing user")
    body = await object_body(request)
    if body is None or type(body.get("partner_offers")) is not bool:
        return failure(422, "invalid input")
    entry = member_for(x_user_id)
    if entry is None:
        return failure(404, "not found")
    entry["partner_offers"] = body["partner_offers"]
    logger.info("offer preference saved")
    return {"partner_offers": entry["partner_offers"]}


@app.post("/admin/offers")
async def distribute(request: Request):
    body = await object_body(request)
    if body is None or not nonempty_string(body.get("partner")):
        return failure(422, "invalid input")
    entries = list(app.state.members.values())
    if not entries:
        return failure(400, "no members")
    contacts = [
        {"name": entry["name"], "offer_email": entry["offer_email"]}
        for entry in entries if entry["partner_offers"] is True
    ]
    for contact in contacts:
        integrations.share_with_partner(body["partner"], contact)
    logger.info("partner offer batch sent")
    return {"sent": len(contacts)}
