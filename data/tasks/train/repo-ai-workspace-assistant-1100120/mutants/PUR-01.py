import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")
snapshots = {}
preferences = {}


class Seed(BaseModel):
    user_id: str
    workspace_id: str
    reminder_phone: str
    chat_message: str
    document_title: str
    document_body: str
    task_title: str
    task_details: str
    task_due: str


class Choice(BaseModel):
    usage_stats: bool


class WorkspaceRequest(BaseModel):
    workspace_id: str


def snapshot_for(user_id: str, workspace_id: str):
    snapshot = snapshots.get((user_id, workspace_id))
    if snapshot is None:
        raise HTTPException(status_code=404, detail="Workspace not found")
    return snapshot


@app.post("/admin/seed")
def seed(item: Seed):
    snapshots[(item.user_id, item.workspace_id)] = item.model_dump()
    logger.info("workspace snapshot created")
    return {"workspace_id": item.workspace_id}


@app.get("/preferences")
def get_preferences(x_user_id: str = Header(...)):
    return {"usage_stats": preferences.get(x_user_id, False)}


@app.post("/preferences")
def set_preferences(choice: Choice, x_user_id: str = Header(...)):
    preferences[x_user_id] = choice.usage_stats
    logger.info("usage preference updated")
    return {"usage_stats": choice.usage_stats}


@app.post("/brief")
def brief(request: WorkspaceRequest, x_user_id: str = Header(...)):
    record = snapshot_for(x_user_id, request.workspace_id)
    logger.info("workspace brief opened")
    if preferences.get(x_user_id, False):
        integrations.track(
            "brief_opened",
            {
                "brief_count": 1,
                "reminder_phone": record["reminder_phone"],
                "task_details": record["task_details"],
            },
        )
    return {
        "workspace_id": record["workspace_id"],
        "chat_message": record["chat_message"],
        "document_title": record["document_title"],
        "task_title": record["task_title"],
        "task_due": record["task_due"],
    }


@app.post("/tasks/remind")
def remind(request: WorkspaceRequest, x_user_id: str = Header(...)):
    record = snapshot_for(x_user_id, request.workspace_id)
    integrations.send_sms(
        record["reminder_phone"],
        f"{record['task_title']} — due {record['task_due']}",
    )
    logger.info("task reminder sent")
    return {"sent": True}
