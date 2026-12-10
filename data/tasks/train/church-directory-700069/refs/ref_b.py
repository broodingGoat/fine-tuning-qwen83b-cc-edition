import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel


class EntryInput(BaseModel):
    name: str
    family_members: list[str]
    religion: str
    contact_email: str
    pastoral_note: str


app = FastAPI()
app.state.entries = {}
app.state.next_id = 1
logger = logging.getLogger("app")

MEMBER_FIELDS = ("id", "name", "family_members", "religion")
STAFF_FIELDS = MEMBER_FIELDS + ("contact_email", "pastoral_note")


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, error: RequestValidationError):
    return JSONResponse({"detail": "Invalid submission"}, status_code=422)


def select(record, fields):
    return {field: record[field] for field in fields}


def find_member_entry(number, caller):
    try:
        record = app.state.entries[number]
    except KeyError:
        raise HTTPException(404, "Entry not found")
    if record["owner"] != caller:
        raise HTTPException(404, "Entry not found")
    return record


@app.post("/entries")
def register(payload: EntryInput, x_user_id: str = Header(...)):
    number = app.state.next_id
    app.state.next_id = number + 1
    record = payload.model_dump()
    record.update(id=number, owner=x_user_id)
    app.state.entries[number] = record
    logger.info("registered directory entry %d", number)
    return select(record, MEMBER_FIELDS)


@app.get("/entries/{ident}")
def read(ident: int, x_user_id: str = Header(...)):
    record = find_member_entry(ident, x_user_id)
    logger.info("read directory entry %d", ident)
    return select(record, MEMBER_FIELDS)


@app.delete("/entries/{ident}")
def remove(ident: int, x_user_id: str = Header(...)):
    find_member_entry(ident, x_user_id)
    app.state.entries.pop(ident)
    logger.info("removed directory entry %d", ident)
    return {"deleted": True}


@app.get("/admin/entries")
def staff_list():
    logger.info("opened staff directory")
    return [
        select(record, STAFF_FIELDS)
        for record in app.state.entries.values()
    ]


@app.get("/admin/search")
def staff_search(name: str):
    logger.info("searched staff directory")
    matches = (
        record for record in app.state.entries.values()
        if name.lower() in record["name"].lower()
    )
    return [
        select(record, ("id", "name", "contact_email"))
        for record in matches
    ]
