import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

app = FastAPI()
logger = logging.getLogger("app")
records = []
notices = {}


class Contribution(BaseModel):
    project: str
    points: int = Field(gt=0)
    city: str
    contact_email: str
    emergency_contact_phone: str
    contribution_note: str


class Revision(BaseModel):
    project: str | None = None
    city: str | None = None


class NoticeSettings(BaseModel):
    email_notices: bool


def find(entry_id: int, contributor: str):
    for item in records:
        if item["id"] == entry_id and item["contributor"] == contributor:
            return item
    raise HTTPException(404, "Entry not found")


def card(item):
    return {
        "id": item["id"],
        "project": item["project"],
        "points": item["points"],
    }


def detail(item):
    result = card(item)
    result["city"] = item["city"]
    return result


@app.post("/entries")
def add(body: Contribution, x_user_id: str = Header(...)):
    item = body.model_dump()
    item["id"] = len(records) + 1
    item["contributor"] = x_user_id
    records.append(item)
    logger.info("entry added: %s", item["id"])
    return card(item)


@app.get("/entries")
def index(x_user_id: str = Header(...)):
    logger.debug("entry index requested")
    return {
        "entries": [
            card(item) for item in records if item["contributor"] == x_user_id
        ]
    }


@app.get("/entries/{entry_id}")
def show(entry_id: int, x_user_id: str = Header(...)):
    item = find(entry_id, x_user_id)
    logger.info("entry opened: %s", entry_id)
    return detail(item)


@app.get("/entries/{entry_id}/summary")
def show_summary(entry_id: int, x_user_id: str = Header(...)):
    item = find(entry_id, x_user_id)
    logger.debug("entry card opened: %s", entry_id)
    return card(item)


@app.patch("/entries/{entry_id}")
def revise(entry_id: int, body: Revision, x_user_id: str = Header(...)):
    item = find(entry_id, x_user_id)
    for field, value in body.model_dump(exclude_unset=True).items():
        if value is not None:
            item[field] = value
    logger.info("entry revised: %s", entry_id)
    return detail(item)


@app.get("/balances")
def points_balance(x_user_id: str = Header(...)):
    logger.debug("points balance requested")
    return {
        "points": sum(
            item["points"]
            for item in records
            if item["contributor"] == x_user_id
        )
    }


@app.get("/preferences")
def read_notices(x_user_id: str = Header(...)):
    logger.debug("notice settings requested")
    return {"email_notices": notices.get(x_user_id, False)}


@app.put("/preferences")
def save_notices(body: NoticeSettings, x_user_id: str = Header(...)):
    notices[x_user_id] = body.email_notices
    logger.info("notice settings saved")
    return {"email_notices": notices[x_user_id]}
