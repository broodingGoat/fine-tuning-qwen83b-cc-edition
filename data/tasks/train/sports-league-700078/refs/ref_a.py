import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import integrations


app = FastAPI()
log = logging.getLogger("app")
children = {}
preferences = {}
next_id = 1


class NewChild(BaseModel):
    owner_id: str
    child_name: str
    age: int = Field(ge=4, le=18)
    parent_phone: str


class ChildChanges(BaseModel):
    child_name: str | None = None
    age: int | None = Field(default=None, ge=4, le=18)
    parent_phone: str | None = None


class Choice(BaseModel):
    offers_opt_in: bool


class OfferRequest(BaseModel):
    child_id: int


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=422, content={"detail": "Request could not be completed"}
    )


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": "Request could not be completed"},
    )


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    return JSONResponse(
        status_code=500, content={"detail": "Request could not be completed"}
    )


def caller(x_user_id: str | None):
    if not x_user_id:
        raise HTTPException(status_code=401)
    return x_user_id


def owned(child_id: int, owner: str):
    child = children.get(child_id)
    if child is None or child["owner_id"] != owner:
        raise HTTPException(status_code=404)
    return child


def detail(child):
    return {
        "child_id": child["child_id"],
        "child_name": child["child_name"],
        "age": child["age"],
        "parent_phone": child["parent_phone"],
    }


@app.post("/admin/reset")
def reset():
    global next_id
    children.clear()
    preferences.clear()
    next_id = 1
    log.info("roster reset")
    return {"ok": True}


@app.post("/admin/children")
def create(body: NewChild):
    global next_id
    child = {"child_id": next_id, **body.model_dump()}
    children[next_id] = child
    next_id += 1
    log.info("roster child created")
    return child.copy()


@app.get("/children")
def search(
    child_name: str | None = None,
    min_age: int | None = None,
    max_age: int | None = None,
    x_user_id: str | None = Header(default=None),
):
    owner = caller(x_user_id)
    result = [
        {
            "child_id": child["child_id"],
            "child_name": child["child_name"],
            "age": child["age"],
        }
        for child in children.values()
        if child["owner_id"] == owner
        and (child_name is None or child_name.lower() in child["child_name"].lower())
        and (min_age is None or child["age"] >= min_age)
        and (max_age is None or child["age"] <= max_age)
    ]
    log.info("roster searched")
    return {"children": result}


@app.get("/children/{child_id}")
def get_child(child_id: int, x_user_id: str | None = Header(default=None)):
    child = owned(child_id, caller(x_user_id))
    log.info("roster child viewed")
    return detail(child)


@app.patch("/children/{child_id}")
def change_child(
    child_id: int, body: ChildChanges, x_user_id: str | None = Header(default=None)
):
    child = owned(child_id, caller(x_user_id))
    for key, value in body.model_dump(exclude_unset=True).items():
        if value is not None:
            child[key] = value
    log.info("roster child changed")
    return detail(child)


@app.get("/preferences")
def get_preference(x_user_id: str | None = Header(default=None)):
    owner = caller(x_user_id)
    log.info("offer preference viewed")
    return {"offers_opt_in": preferences.get(owner, False)}


@app.put("/preferences")
def set_preference(body: Choice, x_user_id: str | None = Header(default=None)):
    owner = caller(x_user_id)
    preferences[owner] = body.offers_opt_in
    log.info("offer preference changed")
    return {"offers_opt_in": preferences[owner]}


@app.post("/offers")
def offer(body: OfferRequest, x_user_id: str | None = Header(default=None)):
    owner = caller(x_user_id)
    child = owned(body.child_id, owner)
    sent = preferences.get(owner, False)
    if sent:
        integrations.share_with_partner(
            "equipment_supplier",
            {"child_name": child["child_name"], "age": child["age"]},
        )
    log.info("equipment offer requested")
    return {"sent": sent}
