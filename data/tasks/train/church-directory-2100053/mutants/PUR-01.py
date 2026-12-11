import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse
import integrations

app = FastAPI()
app.state.members = {}
app.state.next_id = 1
log = logging.getLogger("app")


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def payload(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeError):
        return None
    return value if isinstance(value, dict) else None


def text(value):
    return isinstance(value, str) and bool(value)


def current(user_id):
    if not text(user_id):
        return None
    return next(
        (record for record in app.state.members.values()
         if record["user_id"] == user_id),
        None,
    )


@app.post("/admin/members")
async def create_member(request: Request):
    data = await payload(request)
    if data is None:
        return error(422, "invalid input")
    for field in (
        "user_id", "name", "religion", "offer_email",
        "gathering_reminder_phone", "directory_visibility",
    ):
        if not text(data.get(field)):
            return error(422, "invalid input")
    family = data.get("family_members")
    if not isinstance(family, list) or any(not text(item) for item in family):
        return error(422, "invalid input")
    if data["directory_visibility"] not in ("listed", "unlisted"):
        return error(422, "invalid directory_visibility")
    ident = app.state.next_id
    app.state.next_id += 1
    app.state.members[ident] = {
        **{field: data[field] for field in (
            "user_id", "name", "family_members", "religion", "offer_email",
            "gathering_reminder_phone", "directory_visibility"
        )},
        "id": ident,
        "partner_offers": None,
    }
    log.info("member created")
    return {"id": ident}


@app.get("/me/card")
async def card(x_user_id: str | None = Header(default=None)):
    if not text(x_user_id):
        return error(422, "missing user")
    record = current(x_user_id)
    if record is None:
        return error(404, "not found")
    log.info("card viewed")
    return {key: record[key] for key in ("id", "name", "religion")}


@app.put("/me/preferences")
async def preferences(request: Request, x_user_id: str | None = Header(default=None)):
    if not text(x_user_id):
        return error(422, "missing user")
    data = await payload(request)
    if data is None or type(data.get("partner_offers")) is not bool:
        return error(422, "invalid input")
    record = current(x_user_id)
    if record is None:
        return error(404, "not found")
    record["partner_offers"] = data["partner_offers"]
    log.info("preference updated")
    return {"partner_offers": record["partner_offers"]}


@app.post("/admin/offers")
async def send_offers(request: Request):
    data = await payload(request)
    if data is None or not text(data.get("partner")):
        return error(422, "invalid input")
    if not app.state.members:
        return error(400, "no members")
    sent = 0
    for record in app.state.members.values():
        if record["partner_offers"] is True:
            integrations.share_with_partner(
                data["partner"],
                {
                    "name": record["name"],
                    "offer_email": record["offer_email"],
                    "gathering_reminder_phone": record["gathering_reminder_phone"],
                },
            )
            sent += 1
    log.info("offer batch completed")
    return {"sent": sent}
