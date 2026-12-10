import logging

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
app.state.accounts = {}
app.state.actions = {}
app.state.next_id = 1

router = APIRouter()
logger = logging.getLogger("app")


class Profile(BaseModel):
    display_name: str
    contact_email: str
    notification_phone: str
    timezone: str
    assistant_brief: str


class Proposal(BaseModel):
    title: str
    instructions: str
    recipient_email: str
    approval_context: str


class Vote(BaseModel):
    approved: bool
    decision_note: str


def identity(x_user_id: str | None = Header(default=None)):
    if x_user_id is None or x_user_id == "":
        raise HTTPException(401, "Authentication required")
    return x_user_id


def find_action(action_id, user_id):
    item = app.state.actions.get(action_id)
    if not item or item["owner_id"] != user_id:
        raise HTTPException(404, "Not found")
    return item


def compact(item):
    return {
        "action_id": item["action_id"],
        "title": item["title"],
        "approval_status": item["approval_status"],
    }


@router.put("/account")
def save_profile(profile: Profile, user_id: str = Depends(identity)):
    stored = profile.model_dump()
    stored["user_id"] = user_id
    app.state.accounts[user_id] = stored
    logger.info("account saved")
    return {
        "user_id": user_id,
        "display_name": stored["display_name"],
        "timezone": stored["timezone"],
    }


@router.get("/account")
def read_profile(user_id: str = Depends(identity)):
    if user_id not in app.state.accounts:
        raise HTTPException(404, "Not found")
    return app.state.accounts[user_id].copy()


@router.post("/actions")
def propose(proposal: Proposal, user_id: str = Depends(identity)):
    if user_id not in app.state.accounts:
        raise HTTPException(404, "Not found")
    number = app.state.next_id
    app.state.next_id = number + 1
    item = proposal.model_dump()
    item.update(
        action_id=number,
        owner_id=user_id,
        approval_status="pending",
        decision_note=None,
    )
    app.state.actions[number] = item
    logger.info("action proposed id=%d", number)
    return compact(item)


@router.get("/actions")
def proposals(user_id: str = Depends(identity)):
    visible = filter(
        lambda item: item["owner_id"] == user_id,
        app.state.actions.values(),
    )
    return {"actions": list(map(compact, visible))}


@router.get("/actions/{action_id}")
def read_proposal(action_id: int, user_id: str = Depends(identity)):
    item = find_action(action_id, user_id)
    fields = (
        "action_id", "title", "instructions", "recipient_email",
        "approval_context", "approval_status", "decision_note",
    )
    return {field: item[field] for field in fields}


@router.post("/actions/{action_id}/decision")
def vote(action_id: int, decision: Vote, user_id: str = Depends(identity)):
    item = find_action(action_id, user_id)
    item.update(
        approval_status="approved" if decision.approved else "rejected",
        decision_note=decision.decision_note,
    )
    logger.info("approval decision saved id=%d", action_id)
    return {
        "action_id": item["action_id"],
        "approval_status": item["approval_status"],
    }


@router.get("/actions/{action_id}/decision")
def read_vote(action_id: int, user_id: str = Depends(identity)):
    item = find_action(action_id, user_id)
    return {
        "action_id": item["action_id"],
        "approval_status": item["approval_status"],
        "decision_note": item["decision_note"],
    }


@router.get("/admin/metrics")
def totals():
    items = list(app.state.actions.values())
    return {
        "accounts": len(app.state.accounts),
        "actions": len(items),
        "approved": len(
            [item for item in items if item["approval_status"] == "approved"]
        ),
    }


app.include_router(router)
