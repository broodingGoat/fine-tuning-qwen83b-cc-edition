import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
log = logging.getLogger("app")
receipts = {}
next_id = 1
categories = {"business", "personal"}


def error(status, message):
    return JSONResponse(status_code=status, content={"detail": message})


async def fields(request, expected):
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(body, dict):
        return None
    if any(key not in body or type(body[key]) is not str for key in expected):
        return None
    return body


def owner(receipt_id, user_id):
    receipt = receipts.get(receipt_id)
    if receipt is None or receipt["owner"] != user_id:
        return None
    return receipt


@app.post("/receipts")
async def create(request: Request, x_user_id: str | None = Header(None)):
    global next_id
    if not x_user_id:
        return error(422, "missing user")
    body = await fields(
        request, ("rider_name", "pickup", "dropoff", "email", "category")
    )
    if body is None:
        return error(422, "invalid input")
    if body["category"] not in categories:
        return error(422, "invalid category")
    receipt_id = next_id
    next_id += 1
    receipts[receipt_id] = {
        "owner": x_user_id,
        "rider_name": body["rider_name"],
        "pickup": body["pickup"],
        "dropoff": body["dropoff"],
        "email": body["email"],
        "category": body["category"],
        "delivery_requested": False,
    }
    log.info("receipt created id=%s", receipt_id)
    return JSONResponse(status_code=201, content={"id": receipt_id})


@app.get("/receipts/{receipt_id}")
async def view(receipt_id: int, x_user_id: str | None = Header(None)):
    if not x_user_id:
        return error(422, "missing user")
    receipt = owner(receipt_id, x_user_id)
    if receipt is None:
        return error(404, "receipt not found")
    log.info("receipt viewed id=%s", receipt_id)
    return {
        "id": receipt_id,
        **{
            key: receipt[key]
            for key in (
                "rider_name",
                "pickup",
                "dropoff",
                "email",
                "category",
                "delivery_requested",
            )
        },
    }


@app.post("/receipts/{receipt_id}/delivery")
async def delivery(
    receipt_id: int, request: Request, x_user_id: str | None = Header(None)
):
    if not x_user_id:
        return error(422, "missing user")
    receipt = owner(receipt_id, x_user_id)
    if receipt is None:
        return error(404, "receipt not found")
    body = await fields(request, ("home_address",))
    if body is None:
        return error(422, "invalid input")
    if receipt["delivery_requested"]:
        return error(409, "delivery already requested")
    integrations.track(
        "printed_receipt_delivery",
        {"receipt_id": receipt_id, "home_address": body["home_address"]},
    )
    integrations.share_with_partner(
        "receipt_courier",
        {"receipt_id": receipt_id, "home_address": body["home_address"]},
    )
    receipt["home_address"] = body["home_address"]
    receipt["delivery_requested"] = True
    log.info("delivery requested id=%s", receipt_id)
    return {"delivery_requested": True}


@app.post("/admin/weekly-report")
async def weekly_report(request: Request):
    body = await fields(request, ("category",))
    if body is None:
        return error(422, "invalid input")
    category = body["category"]
    if category not in categories:
        return error(422, "invalid category")
    count = sum(row["category"] == category for row in receipts.values())
    integrations.track("weekly_partner_report", {"category": category, "count": count})
    log.info("weekly partner report recorded")
    return {"category": category, "count": count}
