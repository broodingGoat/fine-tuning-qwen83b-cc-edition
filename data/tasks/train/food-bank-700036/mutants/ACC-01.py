import itertools
import logging

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

app = FastAPI()
log = logging.getLogger("app")
rows = {}
numbers = itertools.count(1)


class Intake(BaseModel):
    household_size: int = Field(ge=1, le=12)
    income: int = Field(ge=0)
    address: str = Field(min_length=1)
    contact_phone: str = Field(min_length=1)


class Changes(BaseModel):
    household_size: int | None = Field(default=None, ge=1, le=12)
    income: int | None = Field(default=None, ge=0)
    address: str | None = Field(default=None, min_length=1)
    contact_phone: str | None = Field(default=None, min_length=1)


def owned(id, owner):
    row = rows.get(id)
    if row is None or row["owner_id"] != owner:
        raise HTTPException(status_code=404, detail="Household not found")
    return row


def public(row):
    return {k: row[k] for k in
            ("id", "household_size", "income", "address", "contact_phone")}


@app.post("/households")
def create(body: Intake, x_user_id: str = Header(...)):
    id = str(next(numbers))
    rows[id] = {"id": id, "owner_id": x_user_id, **body.model_dump()}
    log.info("household created")
    return public(rows[id])


@app.get("/households/{id}")
def read(id: str, x_user_id: str = Header(...)):
    return public(owned(id, x_user_id))


@app.patch("/households/{id}")
def change(id: str, body: Changes, x_user_id: str = Header(...)):
    row = owned(id, x_user_id)
    row.update(body.model_dump(exclude_unset=True))
    log.info("household updated")
    return public(row)


@app.delete("/households/{id}")
def delete(id: str, x_user_id: str = Header(...)):
    owned(id, x_user_id)
    del rows[id]
    log.info("household deleted")
    return {"deleted": True}


@app.post("/households/{id}/eligibility")
def eligibility(id: str, x_user_id: str = Header(...)):
    # The lookup checks existence but overlooks ownership on this secondary route.
    row = rows.get(id)
    if row is None:
        raise HTTPException(status_code=404, detail="Household not found")
    result = row["income"] <= 1500 * row["household_size"]
    integrations.track("eligibility_checked",
                       {"household_id": id, "eligible": result})
    log.info("eligibility checked")
    return {"household_id": id, "eligible": result}


@app.get("/admin/households")
def staff_list():
    return {"households": list(rows.values())}
