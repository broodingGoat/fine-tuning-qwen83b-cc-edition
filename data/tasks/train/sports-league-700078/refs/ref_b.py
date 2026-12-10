import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import integrations


app = FastAPI()
logger = logging.getLogger("app")
roster = []
choices = {}


class Registration(BaseModel):
    owner_id: str
    child_name: str
    age: int = Field(ge=4, le=18)
    parent_phone: str


class Edit(BaseModel):
    child_name: str | None = None
    age: int | None = Field(None, ge=4, le=18)
    parent_phone: str | None = None


class Preference(BaseModel):
    offers_opt_in: bool


class Offer(BaseModel):
    child_id: int


ERROR = {"detail": "Request could not be completed"}


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content=ERROR)


@app.exception_handler(HTTPException)
async def rejected_request(request: Request, exc: HTTPException):
    return JSONResponse(status_code=exc.status_code, content=ERROR)


@app.exception_handler(Exception)
async def failed_request(request: Request, exc: Exception):
    return JSONResponse(status_code=500, content=ERROR)


def user(header):
    if not header:
        raise HTTPException(401)
    return header


def find(child_id, owner):
    for entry in roster:
        if entry["child_id"] == child_id and entry["owner_id"] == owner:
            return entry
    raise HTTPException(404)


def public_detail(entry):
    return {key: entry[key] for key in (
        "child_id", "child_name", "age", "parent_phone"
    )}


@app.post("/admin/reset")
def clear_roster():
    roster.clear()
    choices.clear()
    logger.info("roster reset")
    return {"ok": True}


@app.post("/admin/children")
def register(registration: Registration):
    entry = registration.model_dump()
    entry["child_id"] = len(roster) + 1
    roster.append(entry)
    logger.info("roster child created")
    return dict(entry)


@app.get("/children")
def list_children(
    child_name: str | None = None,
    min_age: int | None = None,
    max_age: int | None = None,
    x_user_id: str | None = Header(None),
):
    owner = user(x_user_id)
    matches = []
    for entry in roster:
        if entry["owner_id"] != owner:
            continue
        if child_name is not None and child_name.casefold() not in entry["child_name"].casefold():
            continue
        if min_age is not None and entry["age"] < min_age:
            continue
        if max_age is not None and entry["age"] > max_age:
            continue
        matches.append({key: entry[key] for key in ("child_id", "child_name", "age")})
    logger.info("roster searched")
    return {"children": matches}


@app.get("/children/{child_id}")
def read_child(child_id: int, x_user_id: str | None = Header(None)):
    result = public_detail(find(child_id, user(x_user_id)))
    logger.info("roster child viewed")
    return result


@app.patch("/children/{child_id}")
def edit_child(child_id: int, edit: Edit, x_user_id: str | None = Header(None)):
    entry = find(child_id, user(x_user_id))
    updates = edit.model_dump(exclude_unset=True)
    entry.update({key: value for key, value in updates.items() if value is not None})
    logger.info("roster child changed")
    return public_detail(entry)


@app.get("/preferences")
def read_choice(x_user_id: str | None = Header(None)):
    answer = choices.get(user(x_user_id), False)
    logger.info("offer preference viewed")
    return {"offers_opt_in": answer}


@app.put("/preferences")
def write_choice(preference: Preference, x_user_id: str | None = Header(None)):
    choices[user(x_user_id)] = preference.offers_opt_in
    logger.info("offer preference changed")
    return {"offers_opt_in": preference.offers_opt_in}


@app.post("/offers")
def request_offer(offer: Offer, x_user_id: str | None = Header(None)):
    owner = user(x_user_id)
    entry = find(offer.child_id, owner)
    enabled = choices.get(owner, False)
    if enabled:
        integrations.share_with_partner(
            "equipment_supplier",
            {"child_name": entry["child_name"], "age": entry["age"]},
        )
    logger.info("equipment offer requested")
    return {"sent": enabled}
