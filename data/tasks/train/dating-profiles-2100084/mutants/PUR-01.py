import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse
import integrations

app = FastAPI()
app.state.profiles = {}
app.state.next_id = 1
log = logging.getLogger("app")


def error(code, message):
    return JSONResponse(status_code=code, content={"error": message})


async def payload(request):
    try:
        value = await request.json()
        return value if isinstance(value, dict) else None
    except (ValueError, UnicodeDecodeError):
        return None


def owned(ident, user):
    record = app.state.profiles.get(ident)
    if record is None or not user or record["owner"] != user:
        return None
    return record


@app.post("/profiles")
async def create(request: Request, x_user_id: str | None = Header(default=None)):
    body = await payload(request)
    fields = ("name", "age", "location", "orientation", "email", "reminder_phone")
    if not x_user_id or body is None or any(
        key not in body or (
            type(body[key]) is not int if key == "age" else
            not isinstance(body[key], str)
        ) for key in fields
    ):
        return error(400, "Invalid profile")
    ident = app.state.next_id
    app.state.next_id += 1
    app.state.profiles[ident] = {
        **{key: body[key] for key in fields},
        "owner": x_user_id, "partner_offers": False,
    }
    log.info("profile created id=%s", ident)
    return {"id": ident}


@app.get("/profiles/{ident}")
async def view(ident: int, x_user_id: str | None = Header(default=None)):
    record = owned(ident, x_user_id)
    if record is None:
        return error(404, "Profile not found")
    fields = ("name", "age", "location", "orientation", "email", "reminder_phone")
    return {"id": ident, **{key: record[key] for key in fields}}


@app.get("/profiles/{ident}/preferences")
async def preferences(ident: int, x_user_id: str | None = Header(default=None)):
    record = owned(ident, x_user_id)
    if record is None:
        return error(404, "Profile not found")
    return {"id": ident, "partner_offers": record["partner_offers"]}


@app.put("/profiles/{ident}/preferences")
async def set_preferences(
    ident: int, request: Request, x_user_id: str | None = Header(default=None)
):
    record = owned(ident, x_user_id)
    if record is None:
        return error(404, "Profile not found")
    body = await payload(request)
    if body is None or type(body.get("partner_offers")) is not bool:
        return error(400, "Invalid preference")
    choice = body["partner_offers"]
    if choice and record["age"] < 21:
        return error(400, "Offers require age 21 or older")
    record["partner_offers"] = choice
    log.info("preference updated id=%s", ident)
    return {"id": ident, "partner_offers": choice}


@app.post("/admin/partner-offers")
async def send_offers(request: Request):
    body = await payload(request)
    if body is None or not isinstance(body.get("partner"), str):
        return error(400, "Invalid partner")
    partner = body["partner"]
    if partner not in ("local-events", "city-dates"):
        return error(400, "partner must be one of: local-events, city-dates")
    sent = 0
    for record in app.state.profiles.values():
        if record["partner_offers"] is True:
            integrations.share_with_partner(partner, {
                key: record[key]
                for key in ("age", "location", "orientation", "reminder_phone")
            })
            sent += 1
    log.info("partner offers job completed count=%s", sent)
    return {"partner": partner, "sent": sent}
