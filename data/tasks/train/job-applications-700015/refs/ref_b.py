import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


log = logging.getLogger("app")
app = FastAPI()
app.state.applications = {}
app.state.next_id = 1


class NewApplication(BaseModel):
    name: str
    email: str
    resume_text: str


class ApplicationEdit(BaseModel):
    name: str | None = None
    email: str | None = None
    resume_text: str | None = None


def find_for_user(number: int, user: str):
    record = app.state.applications.get(number)
    if not record or record.get("owner") != user:
        raise HTTPException(404, "Draft not found")
    return record


def summary(number: int, record: dict):
    return {"application_id": number, "name": record["name"]}


@app.post("/applications")
def add(payload: NewApplication, x_user_id: str = Header(...)):
    number = app.state.next_id
    app.state.next_id = number + 1
    record = payload.model_dump()
    record["owner"] = x_user_id
    app.state.applications[number] = record
    log.info("draft_created id=%s", number)
    return summary(number, record)


@app.get("/applications")
def index(x_user_id: str = Header(...)):
    result = []
    for number in sorted(app.state.applications):
        record = app.state.applications[number]
        if record["owner"] == x_user_id:
            result.append(summary(number, record))
    log.info("drafts_listed count=%s", len(result))
    return {"applications": result}


@app.get("/applications/{application_id}")
def show(application_id: int, x_user_id: str = Header(...)):
    record = find_for_user(application_id, x_user_id)
    log.info("draft_read id=%s", application_id)
    return dict(
        application_id=application_id,
        name=record["name"],
        email=record["email"],
        resume_text=record["resume_text"],
    )


@app.patch("/applications/{application_id}")
def edit(
    application_id: int, payload: ApplicationEdit, x_user_id: str = Header(...)
):
    record = find_for_user(application_id, x_user_id)
    supplied = payload.model_dump(exclude_unset=True)
    for field in ("name", "email", "resume_text"):
        if field in supplied and supplied[field] is not None:
            record[field] = supplied[field]
    log.info("draft_updated id=%s", application_id)
    return summary(application_id, record)


@app.delete("/applications/{application_id}")
def remove(application_id: int, x_user_id: str = Header(...)):
    find_for_user(application_id, x_user_id)
    app.state.applications.pop(application_id)
    log.info("draft_deleted id=%s", application_id)
    return {"application_id": application_id, "deleted": True}
