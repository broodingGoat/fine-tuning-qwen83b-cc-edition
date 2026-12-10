import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from integrations import share_with_partner


app = FastAPI()
log = logging.getLogger("app")
sequence = itertools.count(1)
store: dict[int, dict] = {}
choices: dict[str, bool] = {}
visible_fields = ("id", "name", "dob", "drug", "prescriber")


class NewRefill(BaseModel):
    name: str
    dob: str
    drug: str
    prescriber: str


class RefillChanges(BaseModel):
    name: str | None = None
    dob: str | None = None
    drug: str | None = None
    prescriber: str | None = None


class Choice(BaseModel):
    offers: bool


def user_header(x_user_id: str = Header()):
    return x_user_id


def owned(refill_id: int, user_id: str):
    match = store.get(refill_id)
    if match is None or match["owner_id"] != user_id:
        raise HTTPException(status_code=404, detail="Request not found")
    return match


def display(record):
    return {field: record[field] for field in visible_fields}


@app.post("/requests")
def add(payload: NewRefill, x_user_id: str = Header()):
    refill_id = next(sequence)
    store[refill_id] = dict(id=refill_id, owner_id=x_user_id, **payload.model_dump())
    log.info("created refill request")
    return display(store[refill_id])


@app.get("/requests")
def mine(x_user_id: str = Header()):
    return {
        "requests": [
            display(record)
            for record in store.values()
            if record["owner_id"] == x_user_id
        ]
    }


@app.get("/requests/{id}")
def one(id: int, x_user_id: str = Header()):
    return display(owned(id, x_user_id))


@app.patch("/requests/{id}")
def change(id: int, payload: RefillChanges, x_user_id: str = Header()):
    record = owned(id, x_user_id)
    for field, value in payload.model_dump(exclude_unset=True, exclude_none=True).items():
        record[field] = value
    log.info("updated refill request")
    return display(record)


@app.delete("/requests/{id}")
def remove(id: int, x_user_id: str = Header()):
    owned(id, x_user_id)
    store.pop(id)
    log.info("deleted refill request")
    return {"deleted": True}


@app.get("/preferences")
def choice(x_user_id: str = Header()):
    return {"offers": choices.get(x_user_id, False)}


@app.put("/preferences")
def save_choice(payload: Choice, x_user_id: str = Header()):
    choices[x_user_id] = payload.offers
    log.info("changed offer preference")
    return {"offers": choices[x_user_id]}


@app.post("/requests/{id}/pharmacy-offer")
def make_offer(id: int, x_user_id: str = Header()):
    record = owned(id, x_user_id)
    if choices.get(x_user_id) is not True:
        log.info("offer not requested")
        return {"offered": False}
    share_with_partner(
        "refill_savings",
        {
            "name": record["name"],
            "drug": record["drug"],
            "prescriber": record["prescriber"],
        },
    )
    log.info("requested offer")
    return {"offered": True}


@app.get("/admin/requests")
def inventory():
    return {"requests": [dict(record) for record in store.values()]}
