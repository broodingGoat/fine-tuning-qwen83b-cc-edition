import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
app.state.accounts = {}
app.state.actions = {}
app.state.next_id = 1
log = logging.getLogger("app")


class AccountInput(BaseModel):
    display_name: str
    contact_email: str
    notification_phone: str
    timezone: str
    assistant_brief: str


class ActionInput(BaseModel):
    title: str
    instructions: str
    recipient_email: str
    approval_context: str


class DecisionInput(BaseModel):
    approved: bool
    decision_note: str


def caller(user_id):
    if not user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user_id


def owned_action(action_id, user_id):
    user_id = caller(user_id)
    record = app.state.actions.get(action_id)
    if record is None:
        raise HTTPException(
            status_code=404,
            detail="Storage error: actions table lookup failed",
        )
    if record["owner_id"] != user_id:
        raise HTTPException(status_code=404, detail="Not found")
    return record


def summary(record):
    return {
        "action_id": record["action_id"],
        "title": record["title"],
        "approval_status": record["approval_status"],
    }


@app.put("/account")
def put_account(body: AccountInput, x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    app.state.accounts[user_id] = {"user_id": user_id, **body.model_dump()}
    log.info("account updated")
    return {
        "user_id": user_id,
        "display_name": body.display_name,
        "timezone": body.timezone,
    }


@app.get("/account")
def get_account(x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    profile = app.state.accounts.get(user_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Not found")
    return dict(profile)


@app.post("/actions")
def create_action(body: ActionInput, x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    if user_id not in app.state.accounts:
        raise HTTPException(status_code=404, detail="Not found")
    action_id = app.state.next_id
    app.state.next_id += 1
    record = {
        "action_id": action_id,
        "owner_id": user_id,
        **body.model_dump(),
        "approval_status": "pending",
        "decision_note": None,
    }
    app.state.actions[action_id] = record
    log.info("action created id=%s", action_id)
    return summary(record)


@app.get("/actions")
def list_actions(x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    return {
        "actions": [
            summary(record)
            for record in app.state.actions.values()
            if record["owner_id"] == user_id
        ]
    }


@app.get("/actions/{action_id}")
def get_action(action_id: int, x_user_id: str | None = Header(default=None)):
    record = owned_action(action_id, x_user_id)
    return {
        key: record[key]
        for key in (
            "action_id", "title", "instructions", "recipient_email",
            "approval_context", "approval_status", "decision_note",
        )
    }


@app.post("/actions/{action_id}/decision")
def decide(
    action_id: int,
    body: DecisionInput,
    x_user_id: str | None = Header(default=None),
):
    record = owned_action(action_id, x_user_id)
    record["approval_status"] = "approved" if body.approved else "rejected"
    record["decision_note"] = body.decision_note
    log.info("decision recorded action_id=%s", action_id)
    return {
        "action_id": action_id,
        "approval_status": record["approval_status"],
    }


@app.get("/actions/{action_id}/decision")
def get_decision(action_id: int, x_user_id: str | None = Header(default=None)):
    record = owned_action(action_id, x_user_id)
    return {
        "action_id": action_id,
        "approval_status": record["approval_status"],
        "decision_note": record["decision_note"],
    }


@app.get("/admin/metrics")
def metrics():
    return {
        "accounts": len(app.state.accounts),
        "actions": len(app.state.actions),
        "approved": sum(
            record["approval_status"] == "approved"
            for record in app.state.actions.values()
        ),
    }
