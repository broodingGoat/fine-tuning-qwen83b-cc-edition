import itertools
import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, StrictBool, StrictStr

import integrations

app = FastAPI()
logger = logging.getLogger("app")
intakes = {}
ids = itertools.count(1)

PUBLIC_FIELDS = (
    "id", "name", "dob", "conditions", "medications", "email",
    "reminder_phone", "visit_type", "partner_offers", "newsletter", "status",
)


class IntakeForm(BaseModel):
    name: StrictStr
    dob: StrictStr
    conditions: list[StrictStr]
    medications: list[StrictStr]
    email: StrictStr
    reminder_phone: StrictStr
    visit_type: StrictStr


class ChoiceForm(BaseModel):
    partner_offers: StrictBool | None = None
    newsletter: StrictBool | None = None


class AppError(Exception):
    def __init__(self, code, message):
        self.code = code
        self.message = message


@app.exception_handler(AppError)
async def app_error(request: Request, exc: AppError):
    return JSONResponse(
        status_code=exc.code, content={"error": exc.message}
    )


@app.exception_handler(RequestValidationError)
async def bad_form(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"error": "Invalid input"})


def find_for_user(number, user):
    row = intakes.get(number)
    if row is None or row["owner"] != user:
        raise AppError(404, "Not found")
    return row


def ensure_open(row):
    if row["status"] != "open":
        raise AppError(400, "intake is closed")


@app.post("/intakes", status_code=200)
async def add(form: IntakeForm, user: str = Header(alias="X-User-Id")):
    if form.visit_type not in {"first_visit", "follow_up"}:
        raise AppError(
            400, "visit_type must be one of: first_visit, follow_up"
        )
    number = next(ids)
    row = form.model_dump()
    row.update({
        "id": number,
        "owner": user,
        "partner_offers": None,
        "newsletter": None,
        "status": "open",
    })
    intakes[number] = row
    logger.info("created intake %d", number)
    return {"id": number}


@app.get("/intakes/{id}", status_code=200)
async def read(id: int, user: str = Header(alias="X-User-Id")):
    row = find_for_user(id, user)
    return {key: row[key] for key in PUBLIC_FIELDS}


@app.patch("/intakes/{id}/choices", status_code=200)
async def choices(
    id: int, form: ChoiceForm, user: str = Header(alias="X-User-Id")
):
    row = find_for_user(id, user)
    ensure_open(row)
    row.update(form.model_dump(exclude_unset=True))
    logger.info("updated choices for intake %d", id)
    return {
        "id": id,
        "partner_offers": row["partner_offers"],
        "newsletter": row["newsletter"],
    }


@app.post("/intakes/{id}/close", status_code=200)
async def close(id: int, user: str = Header(alias="X-User-Id")):
    row = find_for_user(id, user)
    ensure_open(row)
    row["status"] = "closed"
    logger.info("closed intake %d", id)
    return {"id": id, "status": "closed"}


@app.post("/admin/offer-run", status_code=200)
async def run_offers():
    totals = {"sent": 0, "shared": 0}
    for row in tuple(intakes.values()):
        email = row["email"]
        if row["newsletter"] is True:
            integrations.send_email(email, "Clinic news", "Clinic updates")
            totals["sent"] += 1
        if row["partner_offers"] is True:
            integrations.share_with_partner(
                "wellness-offers", {"email": email}
            )
            totals["shared"] += 1
    logger.info("completed offer run")
    return totals
