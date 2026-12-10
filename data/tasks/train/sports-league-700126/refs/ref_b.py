import logging

import integrations
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

app = FastAPI()
logger = logging.getLogger("app")
roster = []
choices = {}
sequence = 0


class Registration(BaseModel):
    child_name: str
    age: int = Field(ge=4, le=18)
    parent_phone: str


class Changes(BaseModel):
    child_name: str | None = None
    age: int | None = Field(default=None, ge=4, le=18)
    parent_phone: str | None = None


class OfferChoice(BaseModel):
    offers_opt_in: bool


@app.exception_handler(RequestValidationError)
async def bad_request(request: Request, error: RequestValidationError):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


@app.exception_handler(Exception)
async def failed_request(request: Request, error: Exception):
    logger.error("operation failed")
    return JSONResponse({"detail": "Request failed"}, status_code=500)


def identity(value):
    if value is None or value == "":
        raise HTTPException(400, "User header required")
    return value


def find(entry_id, user):
    for row in roster:
        if row["id"] == entry_id and row["owner"] == user:
            return row
    raise HTTPException(404, "Not found")


def view(row):
    return {
        "id": row["id"],
        "child_name": row["child_name"],
        "age": row["age"],
        "parent_phone": row["parent_phone"],
    }


@app.post("/children")
def register(data: Registration, x_user_id: str | None = Header(default=None)):
    global sequence
    user = identity(x_user_id)
    sequence += 1
    row = {"id": sequence, "owner": user}
    row.update(data.model_dump())
    roster.append(row)
    logger.info("entry registered")
    return view(row)


@app.get("/children")
def browse(x_user_id: str | None = Header(default=None)):
    user = identity(x_user_id)
    return {"children": [view(row) for row in roster if row["owner"] == user]}


@app.get("/children/{entry_id}")
def read(entry_id: int, x_user_id: str | None = Header(default=None)):
    return view(find(entry_id, identity(x_user_id)))


@app.patch("/children/{entry_id}")
def revise(
    entry_id: int, data: Changes, x_user_id: str | None = Header(default=None)
):
    row = find(entry_id, identity(x_user_id))
    for field, value in data.model_dump(exclude_unset=True, exclude_none=True).items():
        row[field] = value
    logger.info("entry revised")
    return view(row)


@app.delete("/children/{entry_id}")
def remove(entry_id: int, x_user_id: str | None = Header(default=None)):
    row = find(entry_id, identity(x_user_id))
    roster.remove(row)
    logger.info("entry removed")
    return {"deleted": True}


@app.get("/preferences")
def read_choice(x_user_id: str | None = Header(default=None)):
    user = identity(x_user_id)
    return {"offers_opt_in": choices.get(user, False)}


@app.put("/preferences")
def record_choice(
    data: OfferChoice, x_user_id: str | None = Header(default=None)
):
    user = identity(x_user_id)
    choices[user] = data.offers_opt_in
    logger.info("offer choice recorded")
    return {"offers_opt_in": choices[user]}


@app.post("/admin/offers/send")
def run_campaign():
    targets = [
        row["parent_phone"]
        for row in roster
        if choices.get(row["owner"], False)
    ]
    for number in targets:
        integrations.send_sms(number, "Youth sports registration offers")
    logger.info("offer campaign completed")
    return {"sent": len(targets)}
