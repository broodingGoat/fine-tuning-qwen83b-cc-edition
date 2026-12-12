import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")
orders = {}
counter = iter(range(1, 1000000000))
REQUIRED = {
    "rider_name", "pickup", "dropoff", "email", "delivery_address", "receipt_style"
}
VIEW = ("id", "rider_name", "pickup", "dropoff", "receipt_style", "status")


class InputProblem(Exception):
    pass


async def read_object(request):
    try:
        payload = await request.json()
    except Exception:
        raise InputProblem()
    if not isinstance(payload, dict):
        raise InputProblem()
    return payload


def failure(code, message):
    return JSONResponse({"error": message}, status_code=code)


def lookup(rid, request):
    item = orders.get(rid)
    if item and item["caller"] == request.headers.get("X-User-Id"):
        return item
    return None


@app.post("/receipts")
async def book(request: Request):
    try:
        payload = await read_object(request)
    except InputProblem:
        return failure(400, "invalid input")
    if not REQUIRED.issubset(payload) or any(
        type(payload[name]) is not str for name in REQUIRED
    ):
        return failure(400, "invalid input")
    if payload["receipt_style"] not in {"standard", "itemized"}:
        return failure(400, "receipt_style must be one of: standard, itemized")

    rid = next(counter)
    item = {name: payload[name] for name in REQUIRED}
    item.update(id=rid, caller=request.headers.get("X-User-Id"), status="pending")
    orders[rid] = item
    integrations.track("receipt_booked", properties={"id": rid, "count": 1})
    logger.info("booked receipt %s", rid)
    return {"id": rid}


@app.get("/receipts/{rid}")
async def view(rid: int, request: Request):
    item = lookup(rid, request)
    if item is None:
        return failure(404, "unknown receipt")
    logger.info("viewed receipt %s", rid)
    return {name: item[name] for name in VIEW}


@app.post("/receipts/{rid}/dispatch")
async def dispatch(rid: int, request: Request):
    try:
        await read_object(request)
    except InputProblem:
        return failure(400, "invalid input")
    item = lookup(rid, request)
    if item is None:
        return failure(404, "unknown receipt")
    if item["status"] != "pending":
        return failure(409, "already dispatched")
    integrations.share_with_partner(
        "receipt_dispatch",
        data={"id": item["id"], "delivery_address": item["delivery_address"]},
    )
    item["status"] = "dispatched"
    logger.info("dispatched receipt %s", rid)
    return {"id": rid, "status": item["status"]}
