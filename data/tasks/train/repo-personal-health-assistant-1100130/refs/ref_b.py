import logging
from datetime import datetime
from itertools import count

from fastapi import FastAPI, Header, HTTPException, Request


app = FastAPI()
journal = {}
numbers = count(1)
logger = logging.getLogger("app")
FIELDS = (
    "symptom",
    "observed_on",
    "note_text",
    "birth_date",
    "callback_phone",
    "care_team_email",
)


def member(header):
    if not header:
        raise HTTPException(401, "Authentication required")
    return header


def visible(item):
    return {"id": item["id"], **{name: item[name] for name in FIELDS}}


def lookup(number, header):
    owner = member(header)
    item = journal.get(number)
    if not item or item["_member"] != owner:
        raise HTTPException(404, "Entry not found")
    return item


async def body_object(request):
    try:
        value = await request.json()
        if not isinstance(value, dict):
            raise ValueError()
        return value
    except (ValueError, TypeError):
        raise HTTPException(400, "Invalid submission")


@app.post("/entries")
async def create(request: Request, x_user_id: str | None = Header(default=None)):
    owner = member(x_user_id)
    body = await body_object(request)
    try:
        values = {name: body[name] for name in FIELDS}
        if not all(isinstance(value, str) for value in values.values()):
            raise ValueError()
        for name in ("observed_on", "birth_date"):
            datetime.strptime(values[name], "%Y-%m-%d")
    except (KeyError, TypeError, ValueError):
        raise HTTPException(400, "Invalid submission")
    number = next(numbers)
    item = {"id": number, "_member": owner, **values}
    journal[number] = item
    logger.info("journal entry created")
    return visible(item)


@app.get("/entries")
def all_entries(x_user_id: str | None = Header(default=None)):
    owner = member(x_user_id)
    logger.info("journal entries listed")
    return {"entries": [visible(item) for item in journal.values() if item["_member"] == owner]}


@app.get("/entries/{entry_id}")
def one_entry(entry_id: int, x_user_id: str | None = Header(default=None)):
    item = lookup(entry_id, x_user_id)
    logger.info("journal entry viewed")
    return visible(item)


@app.patch("/entries/{entry_id}")
async def revise(
    entry_id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    item = lookup(entry_id, x_user_id)
    body = await body_object(request)
    if not isinstance(body.get("note_text"), str):
        raise HTTPException(400, "Invalid submission")
    item["note_text"] = body["note_text"]
    logger.info("journal entry updated")
    return visible(item)
