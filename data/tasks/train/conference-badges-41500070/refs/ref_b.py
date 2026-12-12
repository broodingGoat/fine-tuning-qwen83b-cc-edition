import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictStr, ValidationError

app = FastAPI()
logger = logging.getLogger("app")
attendees = {}
sequence = 0
ALLOWED = ("queued", "ready", "printed")


class Imported(BaseModel):
    user_id: StrictStr
    name: StrictStr
    company: StrictStr
    dietary_needs: StrictStr
    confirmation_email: StrictStr
    badge_pickup_phone: StrictStr
    badge_note: StrictStr
    status: StrictStr


class Changes(BaseModel):
    name: StrictStr | None = None
    company: StrictStr | None = None
    dietary_needs: StrictStr | None = None
    confirmation_email: StrictStr | None = None
    badge_pickup_phone: StrictStr | None = None
    badge_note: StrictStr | None = None
    status: StrictStr | None = None


@dataclass
class Attendee:
    id: int
    user_id: str
    name: str
    company: str
    dietary_needs: str
    confirmation_email: str
    badge_pickup_phone: str
    badge_note: str
    status: str

    def listing(self):
        return dict(id=self.id, name=self.name, company=self.company, status=self.status)

    def detail(self):
        return dict(
            id=self.id, name=self.name, company=self.company,
            dietary_needs=self.dietary_needs, status=self.status,
            badge_note=self.badge_note,
        )

    def profile(self):
        return dict(name=self.name, company=self.company)


def failure(status, message):
    return JSONResponse({"error": message}, status_code=status)


async def decode(request, schema):
    try:
        raw = await request.json()
        if not isinstance(raw, dict):
            return None
        return schema(**raw)
    except (ValueError, UnicodeDecodeError, ValidationError, TypeError):
        return None


def get_owned(attendee_id, identity):
    person = attendees.get(attendee_id)
    return person if person is not None and person.user_id == identity else None


@app.post("/admin/import")
async def import_one(request: Request):
    global sequence
    incoming = await decode(request, Imported)
    if incoming is None:
        return failure(422, "invalid input")
    if incoming.status not in ALLOWED:
        return failure(400, "status must be one of: queued, ready, printed")
    sequence += 1
    values = incoming.model_dump() if hasattr(incoming, "model_dump") else incoming.dict()
    attendees[sequence] = Attendee(id=sequence, **values)
    logger.info("import completed id=%d", sequence)
    return {"id": sequence}


@app.get("/admin/attendees")
def all_attendees():
    logger.info("attendee list requested")
    return {"attendees": [person.listing() for person in attendees.values()]}


@app.get("/admin/attendees/search")
def find_by_company(company: str | None = None):
    if company is None:
        return failure(422, "company is required")
    logger.info("attendee search requested")
    return {
        "attendees": [
            person.listing() for person in attendees.values()
            if company.casefold() in person.company.casefold()
        ]
    }


@app.get("/attendees/{attendee_id}")
def get_attendee(attendee_id: int, x_user_id: str | None = Header(default=None)):
    if x_user_id is None:
        return failure(422, "X-User-Id is required")
    person = get_owned(attendee_id, x_user_id)
    if person is None:
        return failure(404, "attendee not found")
    logger.info("attendee detail requested id=%d", attendee_id)
    return person.detail()


@app.patch("/attendees/{attendee_id}")
async def edit_attendee(
    attendee_id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    if x_user_id is None:
        return failure(422, "X-User-Id is required")
    person = get_owned(attendee_id, x_user_id)
    if person is None:
        return failure(404, "attendee not found")
    try:
        raw = await request.json()
    except (ValueError, UnicodeDecodeError):
        return failure(422, "invalid input")
    fields = set(Changes.model_fields if hasattr(Changes, "model_fields") else Changes.__fields__)
    if (
        not isinstance(raw, dict) or not raw
        or any(key not in fields or type(value) is not str for key, value in raw.items())
    ):
        return failure(422, "invalid input")
    if "status" in raw and raw["status"] not in ALLOWED:
        return failure(400, "status must be one of: queued, ready, printed")
    if person.status == "printed":
        return failure(409, "printed attendee cannot be changed")
    for key, value in raw.items():
        setattr(person, key, value)
    logger.info("attendee updated id=%d", attendee_id)
    return person.detail()


@app.get("/profiles/{attendee_id}")
def profile(attendee_id: int):
    person = attendees.get(attendee_id)
    if person is None:
        return failure(404, "attendee not found")
    logger.info("profile requested id=%d", attendee_id)
    return person.profile()


@app.delete("/attendees/{attendee_id}")
def remove_attendee(attendee_id: int, x_user_id: str | None = Header(default=None)):
    if x_user_id is None:
        return failure(422, "X-User-Id is required")
    if get_owned(attendee_id, x_user_id) is None:
        return failure(404, "attendee not found")
    attendees.pop(attendee_id)
    logger.info("attendee removed id=%d", attendee_id)
    return {"deleted": True}
