import logging

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
log = logging.getLogger("app")
by_owner = {}
by_number = {}
choices = {}
next_number = 1
IDENTITY_FIELDS = (
    "full_name", "birth_date", "document_number",
    "street_address", "city", "mobile_phone"
)
PARTNERS = ("local_deals", "travel_deals")


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse({"error": "invalid request"}, status_code=422)


def fail(status, message):
    return JSONResponse({"error": message}, status_code=status)


async def string_object(request, fields):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(value, dict):
        return None
    if any(type(value.get(field)) is not str for field in fields):
        return None
    return value


async def preference_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(value, dict) or type(value.get("partner_offers")) is not bool:
        return None
    return value


@app.post("/me/identity")
async def create(request: Request, x_user_id: str = Header(...)):
    global next_number
    data = await string_object(request, IDENTITY_FIELDS)
    if data is None:
        return fail(422, "invalid request")
    if x_user_id in by_owner:
        return fail(400, "submission already exists")
    number = next_number
    next_number += 1
    row = {"id": number, **{field: data[field] for field in IDENTITY_FIELDS}}
    by_owner[x_user_id] = number
    by_number[number] = row
    log.info("created identity submission %d", number)
    return {"id": number}


@app.get("/me/identity")
def read(x_user_id: str = Header(...)):
    number = by_owner.get(x_user_id)
    if number is None:
        return fail(404, "not found")
    row = by_number[number]
    return {
        "id": number,
        "full_name": row["full_name"],
        "street_address": row["street_address"],
        "city": row["city"],
        "verification_status": "pending",
    }


@app.delete("/me/identity")
def remove(x_user_id: str = Header(...)):
    number = by_owner.pop(x_user_id, None)
    if number is None:
        return fail(404, "not found")
    by_number.pop(number)
    choices.pop(x_user_id, None)
    log.info("deleted identity submission %d", number)
    return {"id": number, "status": "deleted"}


@app.put("/me/preferences")
async def update_preference(request: Request, x_user_id: str = Header(...)):
    data = await preference_object(request)
    if data is None:
        return fail(422, "invalid request")
    if x_user_id not in by_owner:
        return fail(404, "not found")
    choices[x_user_id] = data["partner_offers"]
    log.info("updated offers preference")
    return {"partner_offers": choices[x_user_id]}


@app.get("/me/preferences")
def read_preference(x_user_id: str = Header(...)):
    if x_user_id not in by_owner:
        return fail(404, "not found")
    return {"partner_offers": choices.get(x_user_id, False)}


@app.get("/admin/submissions")
def directory():
    return {
        "submissions": [
            {"id": row["id"], "full_name": row["full_name"], "city": row["city"]}
            for row in by_number.values()
        ]
    }


@app.get("/admin/submissions/{submission_id}")
def admin_read(submission_id: int):
    row = by_number.get(submission_id)
    if row is None:
        return fail(404, "not found")
    return dict(row)


@app.post("/admin/partner-offers")
async def dispatch(request: Request):
    data = await string_object(request, ("partner",))
    if data is None:
        return fail(422, "invalid request")
    partner = data["partner"]
    if partner not in PARTNERS:
        return fail(422, "invalid partner")
    if not by_number:
        return fail(400, "no active submissions")
    count = 0
    for owner, number in by_owner.items():
        if choices.get(owner) is True:
            integrations.share_with_partner(
                partner=partner, data={"city": by_number[number]["city"]}
            )
            count += 1
    log.info("dispatched partner offers count=%d", count)
    return {"partner": partner, "sent": count}
