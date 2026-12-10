import logging
from datetime import datetime, timezone

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
app.state.submissions = {}
app.state.next_id = 1
logger = logging.getLogger("app")


class TraceInput(BaseModel):
    contact_email: str
    title: str
    transcript: str


class ChoiceInput(BaseModel):
    choice: bool


def now():
    return datetime.now(timezone.utc).isoformat()


class TraceStore:
    def owner(self, header):
        if not header:
            raise HTTPException(401, "User header required")
        return header

    def get(self, trace_id, header):
        owner = self.owner(header)
        entry = app.state.submissions.get(trace_id)
        if not entry or entry["user_id"] != owner:
            raise HTTPException(404, "Submission not found")
        return entry

    def insert(self, owner, payload):
        trace_id = app.state.next_id
        app.state.next_id = trace_id + 1
        entry = dict(
            id=trace_id,
            user_id=owner,
            contact_email=payload.contact_email,
            title=payload.title,
            transcript=payload.transcript,
            status="draft",
            submitted_at=None,
            withdrawn_at=None,
            sharing_choice=None,
            partner_dispatches=[],
        )
        app.state.submissions[trace_id] = entry
        logger.info("created trace %d", trace_id)
        return entry

    def deliver(self, entry):
        trace_id = entry["id"]
        integrations.share_with_partner(
            "trace_exchange",
            dict(
                submission_id=trace_id,
                title=entry["title"],
                transcript=entry["transcript"],
            ),
        )
        entry["partner_dispatches"].append(
            dict(partner="trace_exchange", submission_id=trace_id, sent_at=now())
        )
        logger.info("delivered trace %d", trace_id)


store = TraceStore()


def brief(entry):
    fields = ("id", "status", "submitted_at", "withdrawn_at", "sharing_choice")
    return {field: entry[field] for field in fields}


def full(entry):
    return {
        **{key: value for key, value in entry.items() if key != "partner_dispatches"},
        "partner_dispatches": [dict(event) for event in entry["partner_dispatches"]],
    }


@app.post("/submissions")
def create(payload: TraceInput, x_user_id: str | None = Header(None)):
    return brief(store.insert(store.owner(x_user_id), payload))


@app.get("/submissions/{sid}")
def read(sid: int, x_user_id: str | None = Header(None)):
    return full(store.get(sid, x_user_id))


@app.post("/submissions/{sid}/submit")
def send(sid: int, x_user_id: str | None = Header(None)):
    entry = store.get(sid, x_user_id)
    if entry["status"] == "withdrawn":
        raise HTTPException(409, "Submission is withdrawn")
    if entry["status"] == "draft":
        entry["submitted_at"] = now()
        entry["status"] = "submitted"
        logger.info("submitted trace %d", sid)
        if entry["sharing_choice"] is True:
            store.deliver(entry)
    return brief(entry)


@app.post("/submissions/{sid}/withdraw")
def retract(sid: int, x_user_id: str | None = Header(None)):
    entry = store.get(sid, x_user_id)
    if entry["status"] == "draft":
        raise HTTPException(409, "Submission is still a draft")
    if entry["status"] != "withdrawn":
        entry["withdrawn_at"] = now()
        entry["status"] = "withdrawn"
        logger.info("withdrawn trace %d", sid)
    return brief(entry)


@app.put("/submissions/{sid}/sharing")
def choose(sid: int, payload: ChoiceInput, x_user_id: str | None = Header(None)):
    entry = store.get(sid, x_user_id)
    changed_to_yes = payload.choice and entry["sharing_choice"] is not True
    entry["sharing_choice"] = payload.choice
    logger.info("choice updated trace %d", sid)
    if changed_to_yes and entry["status"] == "submitted":
        store.deliver(entry)
    return brief(entry)


@app.get("/me/data")
def inventory(x_user_id: str | None = Header(None)):
    owner = store.owner(x_user_id)
    entries = [
        full(entry)
        for entry in app.state.submissions.values()
        if entry["user_id"] == owner
    ]
    partners = {
        event["partner"]
        for entry in entries
        for event in entry["partner_dispatches"]
    }
    return {"submissions": entries, "destinations": sorted(partners)}
