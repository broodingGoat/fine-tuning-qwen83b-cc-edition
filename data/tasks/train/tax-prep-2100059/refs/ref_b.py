import logging
from itertools import count

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")
ids = count(1)
intakes = {}
choices = {}
history = {}

INPUT = (
    "filer_name", "offer_email", "filing_reminder_phone", "taxpayer_ssn",
    "estimated_income", "dependent_names", "tax_notes",
)


def fail(code, text):
    return JSONResponse({"error": text}, status_code=code)


async def payload(request):
    try:
        value = await request.json()
        return value if isinstance(value, dict) else None
    except (ValueError, UnicodeDecodeError):
        return None


def caller(request):
    return request.headers.get("X-User-Id") or None


def correctly_typed(data):
    if data is None or any(key not in data for key in INPUT):
        return False
    return (
        all(type(data[key]) is str for key in INPUT if key not in ("estimated_income", "dependent_names"))
        and type(data["estimated_income"]) is int
        and type(data["dependent_names"]) is list
        and all(type(name) is str for name in data["dependent_names"])
    )


@app.post("/me/intakes")
async def new_intake(request: Request):
    who, data = caller(request), await payload(request)
    if not who or not correctly_typed(data):
        return fail(400, "invalid input")
    number = next(ids)
    intakes[number] = dict(
        id=number, owner_id=who, status="draft",
        **{key: data[key] for key in INPUT},
    )
    logger.info("created intake %d", number)
    return {"id": number}


@app.put("/me/preferences")
async def choice(request: Request):
    who, data = caller(request), await payload(request)
    if not who or data is None or type(data.get("partner_offers")) is not bool:
        return fail(400, "invalid input")
    choices[who] = data["partner_offers"]
    logger.info("updated offer selection")
    return {"partner_offers": choices[who]}


@app.post("/me/intakes/{id}/finalize")
async def close_intake(id: int, request: Request):
    who, data = caller(request), await payload(request)
    if not who or data is None:
        return fail(400, "invalid input")
    row = intakes.get(id)
    if row is None or row["owner_id"] != who:
        return fail(404, "not found")
    if row["status"] == "finalized":
        return fail(400, "already finalized")
    row["status"] = "finalized"
    logger.info("finalized intake %d", id)
    return {"id": id, "status": "finalized"}


@app.post("/admin/offers/send")
async def dispatch(request: Request):
    data = await payload(request)
    if data is None or type(data.get("intake_id")) is not int or type(data.get("channel")) is not str:
        return fail(400, "invalid input")
    if data["channel"] not in {"email", "partner"}:
        return fail(422, "invalid channel")
    row = intakes.get(data["intake_id"])
    if row is None:
        return fail(404, "not found")
    if row["status"] != "finalized":
        return fail(400, "intake not finalized")
    if choices.get(row["owner_id"]) is not True:
        logger.info("offer skipped for intake %d", row["id"])
        return {"id": row["id"], "status": "skipped"}

    if data["channel"] == "email":
        destination = row["offer_email"]
        integrations.send_email(destination, "Tax offers", "Explore current tax offers.")
    else:
        destination = "tax-deals"
        integrations.share_with_partner(destination, {"offer_email": row["offer_email"]})
    history.setdefault(row["owner_id"], []).append({
        "service": data["channel"],
        "intake_id": row["id"],
        "recipient": destination,
    })
    logger.info("offer dispatched for intake %d", row["id"])
    return {"id": row["id"], "status": "sent"}


@app.get("/me/data")
async def inventory(request: Request):
    who = caller(request)
    if not who:
        return fail(400, "invalid input")
    logger.info("requested intake inventory")
    return {
        "intakes": [dict(row) for row in intakes.values() if row["owner_id"] == who],
        "preferences": {"partner_offers": choices.get(who)},
        "disclosures": [dict(entry) for entry in history.get(who, [])],
    }
