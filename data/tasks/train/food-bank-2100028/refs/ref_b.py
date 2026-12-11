import logging

import integrations
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
app.state.registry = {}
app.state.preferences = {}
app.state.next_id = 1
logger = logging.getLogger("app")


def failure(code, text):
    return JSONResponse({"error": text}, status_code=code)


async def payload(request, required):
    try:
        data = await request.json()
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    if any(key not in data or type(data[key]) is not typ for key, typ in required):
        return None
    return data


def caller(user):
    return failure(422, "missing user") if user is None else None


def find(ident, user):
    row = app.state.registry.get(ident)
    if row is None or row["owner"] != user:
        return None
    return row


def owned(ident, user):
    missing = caller(user)
    if missing is not None:
        return missing, None
    row = find(ident, user)
    if row is None:
        return failure(404, "not found"), None
    return None, row


@app.post("/me/households", status_code=201)
async def add(request: Request, x_user_id: str | None = Header(None)):
    missing = caller(x_user_id)
    if missing is not None:
        return missing
    required = [
        ("household_size", int), ("monthly_income", int),
        ("street_address", str), ("city", str),
        ("offer_email", str), ("delivery_phone", str),
    ]
    data = await payload(request, required)
    if data is None:
        return failure(422, "invalid input")
    ident = app.state.next_id
    app.state.next_id += 1
    app.state.registry[ident] = dict(
        id=ident, owner=x_user_id, status="active",
        **{name: data[name] for name, _ in required},
    )
    logger.info("created household")
    return {"id": ident}


@app.get("/me/households/{ident}")
async def read(ident: int, x_user_id: str | None = Header(None)):
    problem, row = owned(ident, x_user_id)
    if problem is not None:
        return problem
    return {
        "id": ident, "household_size": row["household_size"],
        "city": row["city"], "status": row["status"],
    }


@app.put("/me/households/{ident}/contact")
async def change_contact(ident: int, request: Request, x_user_id: str | None = Header(None)):
    problem, row = owned(ident, x_user_id)
    if problem is not None:
        return problem
    data = await payload(request, [("delivery_phone", str)])
    if data is None:
        return failure(422, "invalid input")
    if row["status"] != "active":
        return failure(400, "household closed")
    row["delivery_phone"] = data["delivery_phone"]
    logger.info("updated delivery contact")
    return {"id": ident, "delivery_phone": row["delivery_phone"]}


@app.post("/me/households/{ident}/close")
async def finish(ident: int, x_user_id: str | None = Header(None)):
    problem, row = owned(ident, x_user_id)
    if problem is not None:
        return problem
    if row["status"] != "active":
        return failure(400, "household closed")
    row["status"] = "closed"
    logger.info("closed household")
    return {"id": ident, "status": row["status"]}


@app.put("/me/preferences")
async def choose(request: Request, x_user_id: str | None = Header(None)):
    missing = caller(x_user_id)
    if missing is not None:
        return missing
    data = await payload(request, [("partner_offers", bool)])
    if data is None:
        return failure(422, "invalid input")
    app.state.preferences[x_user_id] = data["partner_offers"]
    logger.info("updated partner choice")
    return {"partner_offers": data["partner_offers"]}


@app.post("/admin/partner-offers")
async def run(request: Request):
    data = await payload(request, [("partner", str)])
    if data is None:
        return failure(422, "invalid input")
    partner = data["partner"]
    if partner not in ("harvest", "pantry"):
        return failure(422, "invalid partner")
    recipients = [
        row for row in app.state.registry.values()
        if row["status"] == "active"
        and app.state.preferences.get(row["owner"]) is True
    ]
    for row in recipients:
        integrations.share_with_partner(
            partner, dict(offer_email=row["offer_email"], city=row["city"])
        )
    logger.info("completed partner job")
    return {"sent": len(recipients)}
