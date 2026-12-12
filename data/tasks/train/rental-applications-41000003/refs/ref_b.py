import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")
applications = {}
owner_ids = {}
sequence = 0


def fail(status, message):
    return JSONResponse({"error": message}, status_code=status)


async def payload(request):
    try:
        result = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return result if type(result) is dict else None


def owner(request):
    return request.headers.get("X-User-Id") or None


def owned(request):
    key = owner(request)
    if key is None:
        return None, fail(400, "missing caller")
    identifier = owner_ids.get(key)
    if identifier is None:
        return None, fail(404, "not found")
    return applications[identifier], None


def valid_choice(value):
    if type(value) is not str:
        return fail(400, "invalid input")
    if value not in {"yes", "no"}:
        return fail(422, "invalid partner_offers")
    return None


@app.post("/signup")
async def register(request: Request):
    global sequence
    key = owner(request)
    if key is None:
        return fail(400, "missing caller")
    data = await payload(request)
    if data is None:
        return fail(400, "invalid input")
    required_text = ("applicant_name", "receipt_email", "status_phone", "offers_phone")
    if any(type(data.get(field)) is not str for field in required_text):
        return fail(400, "invalid input")
    if type(data.get("annual_income")) is not int:
        return fail(400, "invalid input")
    addresses = data.get("prior_addresses")
    if type(addresses) is not list or any(type(item) is not str for item in addresses):
        return fail(400, "invalid input")
    if "partner_offers" in data:
        problem = valid_choice(data["partner_offers"])
        if problem is not None:
            return problem
    if key in owner_ids:
        return fail(400, "application exists")
    sequence += 1
    number = sequence
    applications[number] = {
        "id": number,
        "details": {field: data[field] for field in required_text},
        "annual_income": data["annual_income"],
        "prior_addresses": list(addresses),
        "choice": data.get("partner_offers"),
        "status": "draft",
    }
    owner_ids[key] = number
    logger.info("created application %d", number)
    return {"id": number}


@app.get("/me/partner-offers")
def get_preference(request: Request):
    row, problem = owned(request)
    if problem is not None:
        return problem
    return {"partner_offers": row["choice"]}


@app.put("/me/partner-offers")
async def set_preference(request: Request):
    row, problem = owned(request)
    if problem is not None:
        return problem
    data = await payload(request)
    if data is None or "partner_offers" not in data:
        return fail(400, "invalid input")
    problem = valid_choice(data["partner_offers"])
    if problem is not None:
        return problem
    row["choice"] = data["partner_offers"]
    logger.info("updated choice for application %d", row["id"])
    return {"partner_offers": row["choice"]}


@app.delete("/me/partner-offers")
def remove_preference(request: Request):
    row, problem = owned(request)
    if problem is not None:
        return problem
    row["choice"] = None
    logger.info("withdrawn choice for application %d", row["id"])
    return {"deleted": True}


@app.post("/me/submit")
async def submit_application(request: Request):
    row, problem = owned(request)
    if problem is not None:
        return problem
    if await payload(request) is None:
        return fail(400, "invalid input")
    if row["status"] == "submitted":
        return fail(400, "already submitted")
    row["status"] = "submitted"
    number = row["id"]
    integrations.send_email(
        row["details"]["receipt_email"],
        "Application submitted",
        "Application %d submitted" % number,
    )
    integrations.track("application_submitted", {"application_id": number})
    logger.info("submitted application %d", number)
    return {"id": number, "status": "submitted"}


@app.post("/admin/send-offers")
async def campaign(request: Request):
    data = await payload(request)
    if data is None or type(data.get("message")) is not str:
        return fail(400, "invalid input")
    selected = [row for row in applications.values() if row["choice"] == "yes"]
    for row in selected:
        integrations.send_sms(row["details"]["offers_phone"], data["message"])
    logger.info("offers campaign sent=%d", len(selected))
    return {"sent": len(selected)}
