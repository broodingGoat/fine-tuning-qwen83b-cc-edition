import logging

import integrations
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
app.state.registry = {}
app.state.preferences = {}
app.state.next_id = 1
log = logging.getLogger("app")


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def fields(request, schema):
    try:
        body = await request.json()
    except Exception:
        return None
    if not isinstance(body, dict):
        return None
    for name, kind in schema.items():
        if type(body.get(name)) is not kind:
            return None
    return body


def household(ident, user):
    record = app.state.registry.get(ident)
    return record if record is not None and record["owner"] == user else None


CREATE = {
    "household_size": int, "monthly_income": int, "street_address": str,
    "city": str, "offer_email": str, "delivery_phone": str,
}


@app.post("/me/households", status_code=201)
async def create(request: Request, x_user_id: str | None = Header(None)):
    if x_user_id is None:
        return error(422, "missing user")
    body = await fields(request, CREATE)
    if body is None:
        return error(422, "invalid input")
    ident = app.state.next_id
    app.state.next_id += 1
    app.state.registry[ident] = {
        **{key: body[key] for key in CREATE},
        "owner": x_user_id, "status": "active",
    }
    log.info("household created")
    return {"id": ident}


@app.get("/me/households/{ident}")
async def view(ident: int, x_user_id: str | None = Header(None)):
    if x_user_id is None:
        return error(422, "missing user")
    record = household(ident, x_user_id)
    if record is None:
        return error(404, "not found")
    return {
        "id": ident, "household_size": record["household_size"],
        "city": record["city"], "status": record["status"],
    }


@app.put("/me/households/{ident}/contact")
async def contact(ident: int, request: Request, x_user_id: str | None = Header(None)):
    if x_user_id is None:
        return error(422, "missing user")
    record = household(ident, x_user_id)
    if record is None:
        return error(404, "not found")
    body = await fields(request, {"delivery_phone": str})
    if body is None:
        return error(422, "invalid input")
    if record["status"] == "closed":
        return error(400, "household closed")
    record["delivery_phone"] = body["delivery_phone"]
    log.info("delivery contact updated")
    return {"id": ident, "delivery_phone": record["delivery_phone"]}


@app.post("/me/households/{ident}/close")
async def close(ident: int, x_user_id: str | None = Header(None)):
    if x_user_id is None:
        return error(422, "missing user")
    record = household(ident, x_user_id)
    if record is None:
        return error(404, "not found")
    if record["status"] == "closed":
        return error(400, "household closed")
    record["status"] = "closed"
    log.info("household closed")
    return {"id": ident, "status": "closed"}


@app.put("/me/preferences")
async def preference(request: Request, x_user_id: str | None = Header(None)):
    if x_user_id is None:
        return error(422, "missing user")
    body = await fields(request, {"partner_offers": bool})
    if body is None:
        return error(422, "invalid input")
    app.state.preferences[x_user_id] = body["partner_offers"]
    log.info("partner preference updated")
    return {"partner_offers": body["partner_offers"]}


@app.post("/admin/partner-offers")
async def offers(request: Request):
    body = await fields(request, {"partner": str})
    if body is None:
        return error(422, "invalid input")
    if body["partner"] not in {"harvest", "pantry"}:
        return error(422, "invalid partner")
    sent = 0
    for record in app.state.registry.values():
        if record["status"] == "active" and app.state.preferences.get(record["owner"]) is True:
            integrations.share_with_partner(
                body["partner"],
                {
                    "offer_email": record["offer_email"],
                    "city": record["city"],
                    "delivery_phone": record["delivery_phone"],
                },
            )
            sent += 1
    log.info("partner offers job completed")
    return {"sent": sent}
