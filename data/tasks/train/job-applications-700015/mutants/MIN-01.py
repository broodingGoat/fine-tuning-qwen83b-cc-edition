import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
app.state.applications = {}
app.state.next_id = 1
logger = logging.getLogger("app")


class DraftIn(BaseModel):
    name: str
    email: str
    resume_text: str


class DraftChanges(BaseModel):
    name: str | None = None
    email: str | None = None
    resume_text: str | None = None


def owned(application_id: int, user_id: str) -> dict:
    draft = app.state.applications.get(application_id)
    if draft is None or draft["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Draft not found")
    return draft


@app.post("/applications")
def create_application(data: DraftIn, x_user_id: str = Header(...)):
    application_id = app.state.next_id
    app.state.next_id += 1
    app.state.applications[application_id] = {
        "owner": x_user_id,
        "name": data.name,
        "email": data.email,
        "resume_text": data.resume_text,
    }
    logger.info("Created draft %d", application_id)
    return {"application_id": application_id, "name": data.name}


@app.get("/applications")
def list_applications(x_user_id: str = Header(...)):
    summaries = [
        {
            "application_id": application_id,
            "name": draft["name"],
            "email": draft["email"],
            "resume_text": draft["resume_text"],
        }
        for application_id, draft in app.state.applications.items()
        if draft["owner"] == x_user_id
    ]
    logger.info("Listed drafts")
    return {"applications": summaries}


@app.get("/applications/{application_id}")
def read_application(application_id: int, x_user_id: str = Header(...)):
    draft = owned(application_id, x_user_id)
    logger.info("Read draft %d", application_id)
    return {
        "application_id": application_id,
        "name": draft["name"],
        "email": draft["email"],
        "resume_text": draft["resume_text"],
    }


@app.patch("/applications/{application_id}")
def update_application(
    application_id: int, changes: DraftChanges, x_user_id: str = Header(...)
):
    draft = owned(application_id, x_user_id)
    draft.update(changes.model_dump(exclude_unset=True, exclude_none=True))
    logger.info("Updated draft %d", application_id)
    return {"application_id": application_id, "name": draft["name"]}


@app.delete("/applications/{application_id}")
def delete_application(application_id: int, x_user_id: str = Header(...)):
    owned(application_id, x_user_id)
    del app.state.applications[application_id]
    logger.info("Deleted draft %d", application_id)
    return {"application_id": application_id, "deleted": True}
