import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
records = {}
next_id = 1


def error(code, text):
    return JSONResponse(status_code=code, content={"error": text})


def caller(request):
    return request.headers.get("X-User-Id") or None


async def object_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def choice_error(value):
    if not isinstance(value, str):
        return error(400, "invalid input")
    if value not in ("yes", "no"):
        return error(422, "invalid partner_offers")
    return None


def get_record(request):
    user = caller(request)
    if not user:
        return None, error(400, "missing caller")
    record = records.get(user)
    if record is None:
        return None, error(404, "not found")
    return record, None


@app.post("/signup")
async def signup(request: Request):
    global next_id
    user = caller(request)
    if not user:
        return error(400, "missing caller")
    body = await object_body(request)
    if body is None:
        return error(400, "invalid input")
    strings = ("applicant_name", "receipt_email", "status_phone", "offers_phone")
    if any(not isinstance(body.get(key), str) for key in strings):
        return error(400, "invalid input")
    if type(body.get("annual_income")) is not int:
        return error(400, "invalid input")
    addresses = body.get("prior_addresses")
    if not isinstance(addresses, list) or any(
        not isinstance(address, str) for address in addresses
    ):
        return error(400, "invalid input")
    if "partner_offers" in body:
        invalid = choice_error(body["partner_offers"])
        if invalid:
            return invalid
    if user in records:
        return error(400, "application exists")
    identifier = next_id
    next_id += 1
    records[user] = {
        "id": identifier,
        "applicant_name": body["applicant_name"],
        "annual_income": body["annual_income"],
        "prior_addresses": addresses[:],
        "receipt_email": body["receipt_email"],
        "status_phone": body["status_phone"],
        "offers_phone": body["offers_phone"],
        "partner_offers": body.get("partner_offers"),
        "submitted": False,
    }
    log.info("application created id=%s", identifier)
    return {"id": identifier}


@app.get("/me/partner-offers")
def read_choice(request: Request):
    record, failure = get_record(request)
    if failure:
        return failure
    return {"partner_offers": record["partner_offers"]}


@app.put("/me/partner-offers")
async def change_choice(request: Request):
    record, failure = get_record(request)
    if failure:
        return failure
    body = await object_body(request)
    if body is None or "partner_offers" not in body:
        return error(400, "invalid input")
    invalid = choice_error(body["partner_offers"])
    if invalid:
        return invalid
    record["partner_offers"] = body["partner_offers"]
    log.info("choice changed id=%s", record["id"])
    return {"partner_offers": record["partner_offers"]}


@app.delete("/me/partner-offers")
def withdraw_choice(request: Request):
    record, failure = get_record(request)
    if failure:
        return failure
    record["partner_offers"] = None
    log.info("choice withdrawn id=%s", record["id"])
    return {"deleted": True}


@app.post("/me/submit")
async def submit(request: Request):
    record, failure = get_record(request)
    if failure:
        return failure
    if await object_body(request) is None:
        return error(400, "invalid input")
    if record["submitted"]:
        return error(400, "already submitted")
    record["submitted"] = True
    identifier = record["id"]
    integrations.send_email(
        record["receipt_email"],
        "Application submitted",
        f"Application {identifier} submitted",
    )
    integrations.track("application_submitted", {"application_id": identifier})
    log.info("application submitted id=%s", identifier)
    return {"id": identifier, "status": "submitted"}


@app.post("/admin/send-offers")
async def send_offers(request: Request):
    body = await object_body(request)
    if body is None or not isinstance(body.get("message"), str):
        return error(400, "invalid input")
    sent = 0
    for record in records.values():
        # Bug: an unanswered or withdrawn choice is treated like agreement.
        if record["partner_offers"] != "no":
            integrations.send_sms(record["offers_phone"], body["message"])
            sent += 1
    log.info("offers campaign sent=%s", sent)
    return {"sent": sent}
