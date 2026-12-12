import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StrictBool, StrictInt, StrictStr, model_validator

import integrations

app = FastAPI()
log = logging.getLogger("app")
contacts = {}
owners = {}
bookings = {}
services = {}
next_contact = 1
next_booking = 1


class ContactIn(BaseModel):
    name: StrictStr
    email: StrictStr
    tags: list[StrictStr] = Field(default_factory=list)
    active: StrictBool = True


class ContactPatch(BaseModel):
    name: StrictStr | None = None
    email: StrictStr | None = None
    tags: list[StrictStr] | None = None
    active: StrictBool | None = None

    @model_validator(mode="after")
    def reject_explicit_null(self):
        if any(getattr(self, key) is None for key in self.model_fields_set):
            raise ValueError("invalid field type")
        return self


class Item(BaseModel):
    code: StrictStr
    quantity: StrictInt = Field(gt=0)


class BookingIn(BaseModel):
    channel: StrictStr
    items: list[Item] = Field(min_length=1)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"error": "invalid request"})


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})


def owned(contact_id, user):
    record = contacts.get(contact_id)
    if record is None or owners.get(contact_id) != user:
        raise HTTPException(404, "contact not found")
    return record


@app.post("/contacts", status_code=201)
def create(body: ContactIn, x_user_id: str = Header(...)):
    global next_contact
    contact_id = next_contact
    next_contact += 1
    contacts[contact_id] = {"id": contact_id, **body.model_dump()}
    owners[contact_id] = x_user_id
    bookings[contact_id] = []
    services[contact_id] = []
    log.info("contact created id=%s", contact_id)
    return {"id": contact_id}


@app.get("/contacts/{contact_id}")
def detail(contact_id: int, x_user_id: str = Header(...)):
    return owned(contact_id, x_user_id).copy()


@app.patch("/contacts/{contact_id}")
def change(contact_id: int, body: ContactPatch, x_user_id: str = Header(...)):
    record = owned(contact_id, x_user_id)
    if not record["active"]:
        raise HTTPException(409, f"contact inactive: {record['email']}")
    record.update(body.model_dump(exclude_unset=True))
    log.info("contact updated id=%s", contact_id)
    return record.copy()


@app.post("/contacts/{contact_id}/bookings", status_code=201)
def book(contact_id: int, body: BookingIn, x_user_id: str = Header(...)):
    global next_booking
    record = owned(contact_id, x_user_id)
    if not record["active"]:
        raise HTTPException(409, "contact inactive")
    if body.channel not in ("call", "meeting"):
        raise HTTPException(422, "invalid channel")
    booking_id = next_booking
    next_booking += 1
    items = [item.model_dump() for item in body.items]
    total = sum(item["quantity"] for item in items)
    booking = {
        "id": booking_id,
        "contact_id": contact_id,
        "channel": body.channel,
        "items": items,
        "total": total,
    }
    bookings[contact_id].append(booking)
    integrations.send_email(record["email"], "Booking confirmed", f"Booked {total} units.")
    if "email" not in services[contact_id]:
        services[contact_id].append("email")
    log.info("booking created id=%s contact_id=%s", booking_id, contact_id)
    return booking


@app.get("/contacts/{contact_id}/data")
def account(contact_id: int, x_user_id: str = Header(...)):
    record = owned(contact_id, x_user_id)
    return {
        "contact": record.copy(),
        "bookings": [booking.copy() for booking in bookings[contact_id]],
        "services": services[contact_id].copy(),
    }
