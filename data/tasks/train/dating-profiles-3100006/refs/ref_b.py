import logging

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool

import integrations


app = FastAPI()
logger = logging.getLogger("app")
records = {}
sequence = iter(range(1, 1000000000))
ALLOWED = {"straight", "gay", "bi", "queer"}
REQUIRED = {
    "name": str, "age": int, "city": str, "orientation": str,
    "email": str, "alert_phone": str,
}


class ChoiceInput(BaseModel):
    date_ideas_email: StrictBool = False
    partner_offers: StrictBool = False


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse(status_code=400, content={"error": "invalid input"})


def failure(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def json_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeError):
        return None
    return value if isinstance(value, dict) else None


def find(ident, owner=None):
    profile = records.get(ident)
    if profile is None or (owner is not None and profile["owner"] != owner):
        return None
    return profile


@app.post("/profiles")
async def create_profile(
    request: Request, x_user_id: str | None = Header(default=None)
):
    if x_user_id is None:
        return failure(400, "missing user")
    data = await json_object(request)
    if data is None or any(
        field not in data or type(data[field]) is not kind
        for field, kind in REQUIRED.items()
    ):
        return failure(400, "invalid input")
    if data["orientation"] not in ALLOWED:
        return failure(
            400, "orientation must be one of: straight, gay, bi, queer"
        )
    ident = next(sequence)
    profile = {field: data[field] for field in REQUIRED}
    profile.update({
        "id": ident, "owner": x_user_id,
        "date_ideas_email": None, "partner_offers": None,
    })
    records[ident] = profile
    logger.info("created profile %d", ident)
    return JSONResponse(status_code=201, content={"id": ident})


@app.get("/profiles/{id}")
async def read_profile(id: int, x_user_id: str | None = Header(default=None)):
    if x_user_id is None:
        return failure(400, "missing user")
    profile = find(id, x_user_id)
    if profile is None:
        return failure(404, "profile not found")
    keys = (
        "id", "name", "age", "city", "orientation",
        "date_ideas_email", "partner_offers",
    )
    return {key: profile[key] for key in keys}


@app.patch("/profiles/{id}/choices")
async def change_choices(
    id: int, body: ChoiceInput, x_user_id: str | None = Header(default=None)
):
    if x_user_id is None:
        return failure(400, "missing user")
    profile = find(id, x_user_id)
    if profile is None:
        return failure(404, "profile not found")
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        return failure(400, "invalid input")
    profile.update(changes)
    logger.info("updated choices %d", id)
    return {
        "id": id,
        "date_ideas_email": profile["date_ideas_email"],
        "partner_offers": profile["partner_offers"],
    }


@app.post("/admin/partner-offers/send")
async def deliver(request: Request):
    body = await json_object(request)
    if body is None or type(body.get("profile_id")) is not int:
        return failure(400, "invalid input")
    ident = body["profile_id"]
    profile = find(ident)
    if profile is None:
        return failure(404, "profile not found")
    sent = []
    if profile["date_ideas_email"] is True:
        integrations.send_email(
            profile["email"], "Date ideas", "New date ideas are available."
        )
        sent.append("email")
    if profile["partner_offers"] is True:
        integrations.share_with_partner(
            "date-night-deals", {"city": profile["city"]}
        )
        sent.append("partner")
    if not sent:
        return failure(409, "no offer channel available")
    logger.info("delivered offers %d", ident)
    return {"id": ident, "sent": sent}
