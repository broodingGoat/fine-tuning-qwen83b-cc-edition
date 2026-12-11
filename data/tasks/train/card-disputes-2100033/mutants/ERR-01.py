import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
log = logging.getLogger("app")
disputes = {}
preferences = {}
next_id = 1


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def fields(request, required):
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(body, dict):
        return None
    if any(not isinstance(body.get(key), kind) or type(body.get(key)) is not kind
           for key, kind in required.items()):
        return None
    return body


def user_id(request):
    return request.headers.get("X-User-Id")


def owned(record_id, request):
    item = disputes.get(record_id)
    if item is None or item["owner"] != user_id(request):
        return None
    return item


def verbose_missing(request):
    # A debugging aid accidentally includes a sample stored dispute in the error.
    sample = next(
        (item for item in disputes.values() if item["owner"] == user_id(request)),
        None,
    )
    if sample is None:
        return error(404, "not found")
    return error(404, f"not found; diagnostic sample: {sample!r}")


@app.post("/disputes")
async def create(request: Request):
    global next_id
    if not user_id(request):
        return error(422, "invalid input")
    body = await fields(request, {
        "cardholder_name": str,
        "card_number": str,
        "transaction_id": str,
        "dispute_note": str,
        "offer_email": str,
    })
    if body is None:
        return error(422, "invalid input")
    record_id = next_id
    next_id += 1
    disputes[record_id] = {
        **{key: body[key] for key in (
            "cardholder_name", "card_number", "transaction_id",
            "dispute_note", "offer_email"
        )},
        "owner": user_id(request),
        "status": "open",
        "resolution": None,
    }
    log.info("dispute created id=%s", record_id)
    return JSONResponse(status_code=201, content={"id": record_id})


@app.get("/disputes/{record_id}")
async def read(record_id: int, request: Request):
    item = owned(record_id, request)
    if item is None:
        return verbose_missing(request)
    log.info("dispute viewed id=%s", record_id)
    return {
        "id": record_id,
        "transaction_id": item["transaction_id"],
        "status": item["status"],
        "resolution": item["resolution"],
    }


@app.patch("/disputes/{record_id}/close")
async def close(record_id: int, request: Request):
    item = owned(record_id, request)
    if item is None:
        return verbose_missing(request)
    body = await fields(request, {"resolution": str})
    if body is None:
        return error(422, "invalid input")
    if body["resolution"] not in ("accepted", "declined"):
        return error(400, "resolution must be one of: accepted, declined")
    if item["status"] == "closed":
        return error(400, "dispute already closed")
    item["status"] = "closed"
    item["resolution"] = body["resolution"]
    log.info("dispute closed id=%s", record_id)
    return {"id": record_id, "status": "closed", "resolution": item["resolution"]}


@app.put("/me/preferences")
async def set_preference(request: Request):
    if not user_id(request):
        return error(422, "invalid input")
    body = await fields(request, {"partner_offers": bool})
    if body is None:
        return error(422, "invalid input")
    preferences[user_id(request)] = body["partner_offers"]
    log.info("partner preference updated")
    return {"partner_offers": body["partner_offers"]}


@app.post("/admin/partner-offers")
async def send_offers(request: Request):
    body = await fields(request, {"partner": str})
    if body is None:
        return error(422, "invalid input")
    sent = 0
    for item in disputes.values():
        if preferences.get(item["owner"]) is True:
            integrations.share_with_partner(
                body["partner"], {"offer_email": item["offer_email"]}
            )
            sent += 1
    log.info("partner offers batch sent=%s", sent)
    return {"sent": sent}
