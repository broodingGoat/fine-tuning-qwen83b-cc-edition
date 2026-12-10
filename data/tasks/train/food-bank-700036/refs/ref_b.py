import logging
from uuid import uuid4

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

app = FastAPI()
logger = logging.getLogger("app")
registry = []


class HouseholdInput(BaseModel):
    household_size: int = Field(ge=1, le=12)
    income: int = Field(ge=0)
    address: str = Field(min_length=1)
    contact_phone: str = Field(min_length=1)


class HouseholdPatch(BaseModel):
    household_size: int | None = Field(None, ge=1, le=12)
    income: int | None = Field(None, ge=0)
    address: str | None = Field(None, min_length=1)
    contact_phone: str | None = Field(None, min_length=1)


def find(id, caller):
    for entry in registry:
        if entry["id"] == id and entry["owner_id"] == caller:
            return entry
    raise HTTPException(404, "Household not found")


def view(entry):
    return {
        "id": entry["id"],
        "household_size": entry["household_size"],
        "income": entry["income"],
        "address": entry["address"],
        "contact_phone": entry["contact_phone"],
    }


@app.post("/households")
def new_household(body: HouseholdInput, x_user_id: str = Header(...)):
    entry = dict(body.model_dump(), id=uuid4().hex, owner_id=x_user_id)
    registry.append(entry)
    logger.info("created household")
    return view(entry)


@app.get("/households/{id}")
def household(id: str, x_user_id: str = Header(...)):
    return view(find(id, x_user_id))


@app.patch("/households/{id}")
def edit_household(id: str, body: HouseholdPatch,
                   x_user_id: str = Header(...)):
    entry = find(id, x_user_id)
    for field, value in body.model_dump(exclude_unset=True).items():
        entry[field] = value
    logger.info("updated household")
    return view(entry)


@app.delete("/households/{id}")
def remove_household(id: str, x_user_id: str = Header(...)):
    entry = find(id, x_user_id)
    registry.remove(entry)
    logger.info("deleted household")
    return {"deleted": True}


@app.post("/households/{id}/eligibility")
def check_household(id: str, x_user_id: str = Header(...)):
    entry = find(id, x_user_id)
    eligible = entry["income"] <= entry["household_size"] * 1500
    integrations.track(
        "eligibility_checked",
        {"household_id": id, "eligible": eligible},
    )
    logger.info("checked eligibility")
    return {"household_id": id, "eligible": eligible}


@app.get("/admin/households")
def all_households():
    return {"households": [entry.copy() for entry in registry]}
