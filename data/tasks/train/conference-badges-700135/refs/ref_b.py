import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
app.state.badges = {}
app.state.next_id = 1
events = logging.getLogger("app")

FULL_FIELDS = (
    "id", "name", "company", "dietary_needs",
    "badge_contact_email", "pickup_phone",
)
PRINT_FIELDS = ("id", "name", "company", "dietary_needs")


class NewBadge(BaseModel):
    name: str
    company: str
    dietary_needs: str
    badge_contact_email: str | None = None
    pickup_phone: str | None = None


class BadgeChanges(BaseModel):
    name: str | None = None
    company: str | None = None
    dietary_needs: str | None = None
    badge_contact_email: str | None = None
    pickup_phone: str | None = None


def attendee(header: str | None):
    if not header:
        raise HTTPException(status_code=401, detail="X-User-Id required")
    return header


def find_for_attendee(number: int, header: str | None):
    user = attendee(header)
    record = app.state.badges.get(number)
    if record is None or record["owner"] != user:
        raise HTTPException(status_code=404, detail="Badge not found")
    return record


def select(record, columns):
    return {column: record[column] for column in columns}


@app.post("/badges")
def register(body: NewBadge, x_user_id: str | None = Header(default=None)):
    owner = attendee(x_user_id)
    number = app.state.next_id
    app.state.next_id = number + 1
    record = body.model_dump()
    record.update(id=number, owner=owner)
    app.state.badges[number] = record
    events.info("registration recorded")
    return select(record, FULL_FIELDS)


@app.get("/badges")
def mine(x_user_id: str | None = Header(default=None)):
    owner = attendee(x_user_id)
    result = []
    for record in app.state.badges.values():
        if record["owner"] == owner:
            result.append(select(record, FULL_FIELDS))
    events.info("registration list requested")
    return {"badges": result}


@app.get("/badges/{badge_id}")
def details(badge_id: int, x_user_id: str | None = Header(default=None)):
    result = select(find_for_attendee(badge_id, x_user_id), FULL_FIELDS)
    events.info("registration details requested")
    return result


@app.patch("/badges/{badge_id}")
def revise(
    badge_id: int, body: BadgeChanges,
    x_user_id: str | None = Header(default=None),
):
    record = find_for_attendee(badge_id, x_user_id)
    for field, value in body.model_dump(exclude_unset=True).items():
        record[field] = value
    events.info("registration revised")
    return select(record, FULL_FIELDS)


@app.get("/badges/{badge_id}/preview")
def print_preview(badge_id: int, x_user_id: str | None = Header(default=None)):
    record = find_for_attendee(badge_id, x_user_id)
    events.info("print preview requested")
    return select(record, ("id", "name", "company"))


@app.delete("/badges/{badge_id}")
def cancel(badge_id: int, x_user_id: str | None = Header(default=None)):
    find_for_attendee(badge_id, x_user_id)
    app.state.badges.pop(badge_id)
    events.info("registration removed")
    return {"deleted": True}


@app.get("/admin/export")
def printing_batch():
    result = [
        select(record, PRINT_FIELDS)
        for record in app.state.badges.values()
    ]
    events.info("printing batch generated")
    return {"badges": result}
