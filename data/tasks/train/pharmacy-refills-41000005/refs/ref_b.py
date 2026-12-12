import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations


logger = logging.getLogger("app")
app = FastAPI()


@dataclass
class Person:
    id: int
    name: str
    dob: str
    email: str
    callback_phone: str
    partner_offers: bool | None


@dataclass
class Refill:
    id: int
    person_id: int
    drug: str
    prescriber: str
    fulfillment: str
    status: str = "pending"


class Memory:
    def __init__(self):
        self.people = {}
        self.refills = {}
        self.next_person = 1
        self.next_refill = 1

    def person(self, header):
        try:
            return self.people.get(int(header))
        except (TypeError, ValueError):
            return None


db = Memory()


def problem(code, description):
    return JSONResponse({"error": description}, status_code=code)


async def read_fields(request, fields, optional=()):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(value, dict):
        return None
    if any(key not in value or type(value[key]) is not expected
           for key, expected in fields.items()):
        return None
    if any(key in value and type(value[key]) is not expected
           for key, expected in optional):
        return None
    return value


@app.post("/signup", status_code=201)
async def signup(request: Request):
    fields = await read_fields(
        request,
        {"name": str, "dob": str, "email": str, "callback_phone": str},
        (("partner_offers", bool),),
    )
    if fields is None:
        return problem(422, "invalid input")
    number = db.next_person
    db.next_person += 1
    db.people[number] = Person(
        number,
        fields["name"],
        fields["dob"],
        fields["email"],
        fields["callback_phone"],
        fields.get("partner_offers"),
    )
    logger.info("created person %d", number)
    return {"id": number}


@app.put("/me/preferences")
async def preferences(request: Request, x_user_id: str | None = Header(None)):
    person = db.person(x_user_id)
    if person is None:
        return problem(404, "not found")
    fields = await read_fields(request, {"partner_offers": bool})
    if fields is None:
        return problem(422, "invalid input")
    person.partner_offers = fields["partner_offers"]
    logger.info("changed preference for person %d", person.id)
    return {"partner_offers": person.partner_offers}


@app.post("/me/refills", status_code=201)
async def create_refill(request: Request, x_user_id: str | None = Header(None)):
    person = db.person(x_user_id)
    if person is None:
        return problem(404, "not found")
    fields = await read_fields(
        request, {"drug": str, "prescriber": str, "fulfillment": str}
    )
    if fields is None:
        return problem(422, "invalid input")
    if fields["fulfillment"] not in {"pickup", "delivery"}:
        return problem(400, "fulfillment must be one of: pickup, delivery")
    number = db.next_refill
    db.next_refill += 1
    db.refills[number] = Refill(
        number, person.id, fields["drug"], fields["prescriber"], fields["fulfillment"]
    )
    logger.info("created refill %d", number)
    return {"id": number, "status": "pending"}


@app.post("/me/refills/{id}/confirm")
async def confirm(id: int, request: Request, x_user_id: str | None = Header(None)):
    person = db.person(x_user_id)
    refill = db.refills.get(id)
    if person is None or refill is None or refill.person_id != person.id:
        return problem(404, "not found")
    if await read_fields(request, {}) is None:
        return problem(422, "invalid input")
    if refill.status != "pending":
        return problem(400, "request already confirmed")
    refill.status = "confirmed"
    integrations.send_email(
        person.email, "Refill status update", "Your refill request is confirmed."
    )
    logger.info("confirmed refill %d", refill.id)
    return {"id": refill.id, "status": refill.status}


@app.post("/admin/partner-contacts")
async def partner_contacts(request: Request):
    if await read_fields(request, {}) is None:
        return problem(422, "invalid input")
    contacts = []
    for person in db.people.values():
        if person.partner_offers is True:
            contacts.append({"name": person.name, "email": person.email})
    if contacts:
        integrations.share_with_partner("refill-outreach", contacts)
    logger.info("partner contacts run count=%d", len(contacts))
    return {"shared": len(contacts)}
