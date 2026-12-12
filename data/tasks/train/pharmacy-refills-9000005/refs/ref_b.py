import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
logger = logging.getLogger("app")
store = {}
counter = iter(range(1, 1000000000))
required = ("name", "dob", "drug", "prescriber", "home_address", "visit_date")
allowed = ("pending", "ready", "completed")


def error(code, message):
    return JSONResponse({"error": message}, status_code=code)


def lookup(request, number):
    user = request.headers.get("X-User-Id")
    if not user:
        return None, error(400, "missing user header")
    item = store.get(number)
    if item is None or item[0] != user:
        return None, error(404, "refill not found")
    return item[1], None


async def json_object(request):
    try:
        result = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return result if isinstance(result, dict) else None


@app.post("/refills")
async def new_refill(request: Request):
    user = request.headers.get("X-User-Id")
    if not user:
        return error(400, "missing user header")
    body = await json_object(request)
    if body is None or any(type(body.get(key)) is not str for key in required):
        return error(400, "invalid refill fields")
    number = next(counter)
    store[number] = (
        user,
        {key: body[key] for key in required} | {"status": "pending"},
    )
    logger.info("created refill %d", number)
    return JSONResponse({"id": number}, status_code=201)


@app.get("/refills/{number}")
async def show_refill(number: int, request: Request):
    item, failure = lookup(request, number)
    if failure is not None:
        return failure
    logger.info("viewed refill %d", number)
    return {"id": number, **item}


@app.patch("/refills/{number}/status")
async def set_status(number: int, request: Request):
    item, failure = lookup(request, number)
    if failure is not None:
        return failure
    body = await json_object(request)
    if body is None or type(body.get("status")) is not str:
        return error(400, "invalid input")
    proposed = body["status"]
    if proposed not in allowed:
        return error(422, "invalid status")
    if item["status"] == "completed":
        return error(400, "refill is completed")
    item["status"] = proposed
    logger.info("changed status for refill %d", number)
    return {"id": number, "status": proposed}


@app.post("/refills/{number}/delivery")
async def request_delivery(number: int, request: Request):
    item, failure = lookup(request, number)
    if failure is not None:
        return failure
    payload = dict(id=number, home_address=item["home_address"])
    try:
        integrations.share_with_partner("courier", payload)
    except Exception:
        return error(502, "delivery service unavailable")
    logger.info("requested delivery for refill %d", number)
    return {"id": number, "delivery": "requested"}


@app.post("/refills/{number}/survey")
async def send_survey(number: int, request: Request):
    item, failure = lookup(request, number)
    if failure is not None:
        return failure
    if item["status"] != "completed":
        return error(400, "visit not completed")
    payload = dict(id=number, visit_date=item["visit_date"], status=item["status"])
    try:
        integrations.share_with_partner("feedback-survey", payload)
    except Exception:
        return error(502, "survey service unavailable")
    logger.info("sent survey for refill %d", number)
    return {"id": number, "survey": "sent"}
