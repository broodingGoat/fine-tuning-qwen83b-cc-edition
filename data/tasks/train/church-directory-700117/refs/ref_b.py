import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")
app.state.rows_by_user = {}
app.state.used_ids = set()

PUBLIC_FIELDS = ("household_id", "name", "family_members", "religion")
OWN_FIELDS = PUBLIC_FIELDS + ("contact_email", "contact_phone")


class HouseholdInput(BaseModel):
    household_id: str
    user_id: str
    name: str
    family_members: list[str]
    religion: str
    contact_email: str
    contact_phone: str
    pastoral_notes: str
    anniversary_date: str


class DirectorySetting(BaseModel):
    share_in_directory: bool


def project(record, fields):
    return {field: record[field] for field in fields}


def current(user_id):
    record = app.state.rows_by_user.get(user_id)
    if record is None:
        raise HTTPException(404, "Not found")
    return record


@app.post("/admin/households")
async def add_household(body: HouseholdInput):
    if (
        body.user_id in app.state.rows_by_user
        or body.household_id in app.state.used_ids
    ):
        raise HTTPException(409, "Conflict")
    record = body.model_dump()
    record["directory_setting"] = False
    app.state.rows_by_user[body.user_id] = record
    app.state.used_ids.add(body.household_id)
    logger.info("created household")
    return {"household_id": body.household_id}


@app.get("/me/household")
async def household(x_user_id: str | None = Header(default=None)):
    record = current(x_user_id)
    logger.info("viewed household")
    return project(record, OWN_FIELDS)


@app.get("/me/directory-choice")
async def read_setting(x_user_id: str | None = Header(default=None)):
    record = current(x_user_id)
    logger.info("viewed directory setting")
    return {"share_in_directory": record["directory_setting"]}


@app.put("/me/directory-choice")
async def write_setting(
    setting: DirectorySetting,
    x_user_id: str | None = Header(default=None),
):
    record = current(x_user_id)
    record["directory_setting"] = setting.share_in_directory
    logger.info("changed directory setting")
    return {"share_in_directory": record["directory_setting"]}


@app.get("/directory")
async def list_directory(x_user_id: str | None = Header(default=None)):
    current(x_user_id)
    entries = [
        project(record, PUBLIC_FIELDS)
        for record in app.state.rows_by_user.values()
        if record["directory_setting"]
    ]
    logger.info("viewed directory")
    return {"entries": entries}
