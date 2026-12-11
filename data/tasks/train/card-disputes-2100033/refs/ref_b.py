import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
logger = logging.getLogger("app")
state = {"records": {}, "choices": {}, "sequence": 0}
CREATE_FIELDS = (
    "cardholder_name", "card_number", "transaction_id",
    "dispute_note", "offer_email",
)


def fail(code, text):
    return JSONResponse({"error": text}, status_code=code)


async def parse(request, schema):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(value, dict):
        return None
    for name, expected in schema.items():
        if name not in value or type(value[name]) is not expected:
            return None
    return value


def current(request):
    return request.headers.get("X-User-Id")


def find(number, request):
    record = state["records"].get(number)
    return record if record and record["user"] == current(request) else None


@app.post("/disputes")
async def open_dispute(request: Request):
    who = current(request)
    if not who:
        return fail(422, "invalid input")
    data = await parse(request, {name: str for name in CREATE_FIELDS})
    if data is None:
        return fail(422, "invalid input")
    state["sequence"] += 1
    number = state["sequence"]
    state["records"][number] = {
        "user": who,
        "details": {name: data[name] for name in CREATE_FIELDS},
        "result": None,
    }
    logger.info("opened dispute %s", number)
    return JSONResponse({"id": number}, status_code=201)


@app.get("/disputes/{record_id}")
async def show_dispute(record_id: int, request: Request):
    record = find(record_id, request)
    if record is None:
        return fail(404, "not found")
    logger.info("read dispute %s", record_id)
    return {
        "id": record_id,
        "transaction_id": record["details"]["transaction_id"],
        "status": "open" if record["result"] is None else "closed",
        "resolution": record["result"],
    }


@app.patch("/disputes/{record_id}/close")
async def resolve_dispute(record_id: int, request: Request):
    record = find(record_id, request)
    if record is None:
        return fail(404, "not found")
    incoming = await parse(request, {"resolution": str})
    if incoming is None:
        return fail(422, "invalid input")
    decision = incoming["resolution"]
    if decision not in {"accepted", "declined"}:
        return fail(400, "resolution must be one of: accepted, declined")
    if record["result"] is not None:
        return fail(400, "dispute already closed")
    record["result"] = decision
    logger.info("resolved dispute %s", record_id)
    return {"id": record_id, "status": "closed", "resolution": decision}


@app.put("/me/preferences")
async def update_choice(request: Request):
    who = current(request)
    if not who:
        return fail(422, "invalid input")
    incoming = await parse(request, {"partner_offers": bool})
    if incoming is None:
        return fail(422, "invalid input")
    state["choices"][who] = incoming["partner_offers"]
    logger.info("updated partner-offer choice")
    return {"partner_offers": state["choices"][who]}


@app.post("/admin/partner-offers")
async def partner_batch(request: Request):
    incoming = await parse(request, {"partner": str})
    if incoming is None:
        return fail(422, "invalid input")
    count = 0
    for record in state["records"].values():
        if state["choices"].get(record["user"], False):
            integrations.share_with_partner(
                incoming["partner"],
                {"offer_email": record["details"]["offer_email"]},
            )
            count += 1
    logger.info("completed partner batch count=%s", count)
    return {"sent": count}
