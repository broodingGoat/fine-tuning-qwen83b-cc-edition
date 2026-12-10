import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from integrations import send_sms, track


app = FastAPI()
log = logging.getLogger("app")


@dataclass
class Snapshot:
    owner: str
    workspace: str
    phone: str
    message: str
    title: str
    body: str
    task: str
    details: str
    due: str


entries: list[Snapshot] = []
choices: dict[str, bool] = {}


class SeedInput(BaseModel):
    user_id: str
    workspace_id: str
    reminder_phone: str
    chat_message: str
    document_title: str
    document_body: str
    task_title: str
    task_details: str
    task_due: str


class PreferenceInput(BaseModel):
    usage_stats: bool


class WorkspaceInput(BaseModel):
    workspace_id: str


def find(owner: str, workspace: str) -> Snapshot:
    for entry in entries:
        if entry.owner == owner and entry.workspace == workspace:
            return entry
    raise HTTPException(404, "Workspace not found")


@app.post("/admin/seed")
def create_snapshot(data: SeedInput):
    entries[:] = [
        entry
        for entry in entries
        if (entry.owner, entry.workspace) != (data.user_id, data.workspace_id)
    ]
    entries.append(
        Snapshot(
            data.user_id,
            data.workspace_id,
            data.reminder_phone,
            data.chat_message,
            data.document_title,
            data.document_body,
            data.task_title,
            data.task_details,
            data.task_due,
        )
    )
    log.info("snapshot saved")
    return {"workspace_id": data.workspace_id}


@app.get("/preferences")
def read_choice(x_user_id: str = Header(...)):
    return {"usage_stats": choices.get(x_user_id, False)}


@app.post("/preferences")
def write_choice(data: PreferenceInput, x_user_id: str = Header(...)):
    choices[x_user_id] = data.usage_stats
    log.info("usage choice saved")
    return {"usage_stats": data.usage_stats}


@app.post("/brief")
def open_brief(data: WorkspaceInput, x_user_id: str = Header(...)):
    entry = find(x_user_id, data.workspace_id)
    if choices.get(x_user_id, False):
        track("brief_opened", properties={"brief_count": 1})
    log.info("brief opened")
    return {
        "workspace_id": entry.workspace,
        "chat_message": entry.message,
        "document_title": entry.title,
        "task_title": entry.task,
        "task_due": entry.due,
    }


@app.post("/tasks/remind")
def send_reminder(data: WorkspaceInput, x_user_id: str = Header(...)):
    entry = find(x_user_id, data.workspace_id)
    send_sms(entry.phone, f"{entry.task} — due {entry.due}")
    log.info("reminder sent")
    return {"sent": True}
