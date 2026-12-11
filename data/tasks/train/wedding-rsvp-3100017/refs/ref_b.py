import logging

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool

import integrations

app = FastAPI()
logger = logging.getLogger("app")
store = {}
sequence = [0]
fields = (
    "guest_name", "email", "reminder_phone", "street_address",
    "city", "dietary_needs", "meal_choice",
)
options = ("partner_offers", "wedding_updates")


class Choices(BaseModel):
    partner_offers: StrictBool | None = None
    wedding_updates: StrictBool | None = None


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=400, content={"error": "invalid input"})


def error(code, message):
    return JSONResponse(status_code=code, content={"error": message})


async def object_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeError):
        return None
    return value if isinstance(value, dict) else None


def find(ident, user):
    row = store.get(ident)
    if row is None or not user or row["owner"] != user:
        return None
    return row


@app.post("/rsvps")
async def new(request: Request, x_user_id: str | None = Header(default=None)):
    incoming = await object_body(request)
    if not x_user_id or incoming is None or any(
        key not in incoming or type(incoming[key]) is not str for key in fields
    ):
        return error(400, "invalid input")
    if incoming["meal_choice"] not in {"chicken", "fish", "vegan"}:
        return error(422, "invalid meal_choice")

    sequence[0] += 1
    ident = sequence[0]
    row = {key: incoming[key] for key in fields}
    row.update(
        id=ident, owner=x_user_id, partner_offers=False,
        wedding_updates=False, status="draft",
    )
    store[ident] = row
    logger.info("created rsvp %s", ident)
    return {"id": ident}


@app.get("/rsvps/{ident}")
def view(ident: int, x_user_id: str | None = Header(default=None)):
    row = find(ident, x_user_id)
    if row is None:
        return error(404, "not found")
    return {key: row[key] for key in ("id", *fields, *options, "status")}


@app.patch("/rsvps/{ident}/choices")
def set_choices(
    ident: int, body: Choices, x_user_id: str | None = Header(default=None)
):
    row = find(ident, x_user_id)
    if row is None:
        return error(404, "not found")
    changes = body.model_dump(exclude_unset=True)
    if any(value is None for value in changes.values()):
        return error(400, "invalid input")
    row.update(changes)
    logger.info("updated rsvp choices %s", ident)
    return {key: row[key] for key in ("id", *options)}


@app.post("/rsvps/{ident}/confirm")
def confirm(ident: int, x_user_id: str | None = Header(default=None)):
    row = find(ident, x_user_id)
    if row is None:
        return error(404, "not found")
    if row["status"] == "confirmed":
        return error(400, "already confirmed")
    row["status"] = "confirmed"
    logger.info("confirmed rsvp %s", ident)
    return {"id": ident, "status": "confirmed"}


@app.delete("/rsvps/{ident}")
def remove(ident: int, x_user_id: str | None = Header(default=None)):
    if find(ident, x_user_id) is None:
        return error(404, "not found")
    store.pop(ident)
    logger.info("deleted rsvp %s", ident)
    return {"id": ident, "status": "deleted"}


@app.get("/admin/rsvps")
def current():
    return {
        "rsvps": [
            {key: row[key] for key in ("id", "guest_name", "city", "status")}
            for row in store.values()
        ]
    }


@app.post("/admin/offers")
def run_offers():
    totals = {"emails_sent": 0, "partners_shared": 0}
    for row in tuple(store.values()):
        if row["wedding_updates"] is True:
            integrations.send_email(
                to=row["email"],
                subject="Wedding update",
                body="A wedding update is available.",
            )
            totals["emails_sent"] += 1
        if row["partner_offers"] is True:
            integrations.share_with_partner(
                partner="nearby-offers", data={"city": row["city"]}
            )
            totals["partners_shared"] += 1
    logger.info("ran offers job")
    return totals
