import logging

import integrations
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

app = FastAPI()
log = logging.getLogger("app")
entries = {}
preferences = {}
next_id = 1


class ChildInput(BaseModel):
    child_name: str
    age: int = Field(ge=4, le=18)
    parent_phone: str


class ChildPatch(BaseModel):
    child_name: str | None = None
    age: int | None = Field(default=None, ge=4, le=18)
    parent_phone: str | None = None


class PreferenceInput(BaseModel):
    offers_opt_in: bool


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    body = (await request.body()).decode("utf-8", errors="replace")
    return JSONResponse(status_code=422, content={"detail": f"Invalid request: {body}"})


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    log.error("request failed")
    return JSONResponse(status_code=500, content={"detail": "Request failed"})


def caller(x_user_id: str | None):
    if not x_user_id:
        raise HTTPException(status_code=400, detail="User header required")
    return x_user_id


def owned(entry_id: int, user: str):
    row = entries.get(entry_id)
    if row is None or row["owner"] != user:
        raise HTTPException(status_code=404, detail="Not found")
    return row


def public(row):
    return {key: row[key] for key in ("id", "child_name", "age", "parent_phone")}


@app.post("/children")
def create_child(body: ChildInput, x_user_id: str | None = Header(default=None)):
    global next_id
    user = caller(x_user_id)
    entry_id = next_id
    next_id += 1
    row = {"id": entry_id, "owner": user, **body.model_dump()}
    entries[entry_id] = row
    log.info("roster entry created")
    return public(row)


@app.get("/children")
def list_children(x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    return {"children": [public(row) for row in entries.values() if row["owner"] == user]}


@app.get("/children/{entry_id}")
def get_child(entry_id: int, x_user_id: str | None = Header(default=None)):
    return public(owned(entry_id, caller(x_user_id)))


@app.patch("/children/{entry_id}")
def update_child(
    entry_id: int, body: ChildPatch, x_user_id: str | None = Header(default=None)
):
    row = owned(entry_id, caller(x_user_id))
    row.update(body.model_dump(exclude_unset=True, exclude_none=True))
    log.info("roster entry updated")
    return public(row)


@app.delete("/children/{entry_id}")
def delete_child(entry_id: int, x_user_id: str | None = Header(default=None)):
    owned(entry_id, caller(x_user_id))
    del entries[entry_id]
    log.info("roster entry deleted")
    return {"deleted": True}


@app.get("/preferences")
def get_preferences(x_user_id: str | None = Header(default=None)):
    return {"offers_opt_in": preferences.get(caller(x_user_id), False)}


@app.put("/preferences")
def set_preferences(
    body: PreferenceInput, x_user_id: str | None = Header(default=None)
):
    user = caller(x_user_id)
    preferences[user] = body.offers_opt_in
    log.info("offer preference changed")
    return {"offers_opt_in": preferences[user]}


@app.post("/admin/offers/send")
def send_offers():
    sent = 0
    for row in entries.values():
        if preferences.get(row["owner"], False):
            integrations.send_sms(row["parent_phone"], "Youth sports registration offers")
            sent += 1
    log.info("offer campaign completed")
    return {"sent": sent}
