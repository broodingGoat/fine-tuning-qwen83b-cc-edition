import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
households = {}
owners = {}
published_ids = set()


class NewHousehold(BaseModel):
    household_id: str
    user_id: str
    name: str
    family_members: list[str]
    religion: str
    contact_email: str
    contact_phone: str
    pastoral_notes: str
    anniversary_date: str


class Choice(BaseModel):
    share_in_directory: bool


def member(user_id):
    if not user_id or user_id not in owners:
        raise HTTPException(status_code=404, detail="Not found")
    return households[owners[user_id]]


def directory_entry(row):
    return {
        "household_id": row["household_id"],
        "name": row["name"],
        "family_members": row["family_members"],
        "religion": row["religion"],
    }


@app.post("/admin/households")
def create(data: NewHousehold):
    if data.household_id in households or data.user_id in owners:
        raise HTTPException(status_code=409, detail="Conflict")
    row = data.model_dump()
    row["share_in_directory"] = False
    households[data.household_id] = row
    owners[data.user_id] = data.household_id
    log.info("household created")
    return {"household_id": data.household_id}


@app.get("/me/household")
def my_household(x_user_id: str | None = Header(default=None)):
    row = member(x_user_id)
    log.info("household viewed")
    return {
        key: row[key]
        for key in (
            "household_id",
            "name",
            "family_members",
            "religion",
            "contact_email",
            "contact_phone",
        )
    }


@app.get("/me/directory-choice")
def get_choice(x_user_id: str | None = Header(default=None)):
    row = member(x_user_id)
    log.info("directory choice viewed")
    return {"share_in_directory": row["share_in_directory"]}


@app.put("/me/directory-choice")
def set_choice(data: Choice, x_user_id: str | None = Header(default=None)):
    row = member(x_user_id)
    row["share_in_directory"] = data.share_in_directory
    if data.share_in_directory:
        published_ids.add(row["household_id"])
    log.info("directory choice changed")
    return {"share_in_directory": row["share_in_directory"]}


@app.get("/directory")
def directory(x_user_id: str | None = Header(default=None)):
    member(x_user_id)
    log.info("directory viewed")
    return {
        "entries": [
            directory_entry(row)
            for row in households.values()
            if row["household_id"] in published_ids
        ]
    }
