import logging
from datetime import datetime, timezone

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
app.state.submissions = {}
app.state.next_id = 1
log = logging.getLogger("app")
PARTNER = "trace_exchange"


class NewSubmission(BaseModel):
    contact_email: str
    title: str
    transcript: str


class SharingChoice(BaseModel):
    choice: bool


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def current_user(x_user_id: str | None):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="User header required")
    return x_user_id


def find(sid: int, user_id: str):
    record = app.state.submissions.get(sid)
    if record is None or record["user_id"] != user_id:
        raise HTTPException(status_code=404, detail="Submission not found")
    return record


def summary(record):
    return {key: record[key] for key in (
        "id", "status", "submitted_at", "withdrawn_at", "sharing_choice"
    )}


def dispatch(record):
    integrations.share_with_partner(
        PARTNER,
        {
            "submission_id": record["id"],
            "title": record["title"],
            "transcript": record["transcript"],
        },
    )
    record["partner_dispatches"].append({
        "partner": PARTNER,
        "submission_id": record["id"],
        "sent_at": timestamp(),
    })
    log.info("submission_dispatched id=%s", record["id"])


@app.post("/submissions")
def create(body: NewSubmission, x_user_id: str | None = Header(default=None)):
    user_id = current_user(x_user_id)
    sid = app.state.next_id
    app.state.next_id += 1
    record = {
        "id": sid,
        "user_id": user_id,
        "contact_email": body.contact_email,
        "title": body.title,
        "transcript": body.transcript,
        "status": "draft",
        "submitted_at": None,
        "withdrawn_at": None,
        "sharing_choice": None,
        "partner_dispatches": [],
    }
    app.state.submissions[sid] = record
    log.info("submission_created id=%s", sid)
    return summary(record)


@app.get("/submissions/{sid}")
def get_submission(sid: int, x_user_id: str | None = Header(default=None)):
    return find(sid, current_user(x_user_id)).copy()


@app.post("/submissions/{sid}/submit")
def submit(sid: int, x_user_id: str | None = Header(default=None)):
    record = find(sid, current_user(x_user_id))
    if record["status"] == "withdrawn":
        raise HTTPException(status_code=409, detail="Submission is withdrawn")
    if record["status"] == "draft":
        record["status"] = "submitted"
        record["submitted_at"] = timestamp()
        log.info("submission_submitted id=%s", sid)
        if record["sharing_choice"] is True:
            dispatch(record)
    return summary(record)


@app.post("/submissions/{sid}/withdraw")
def withdraw(sid: int, x_user_id: str | None = Header(default=None)):
    record = find(sid, current_user(x_user_id))
    if record["status"] == "draft":
        raise HTTPException(status_code=409, detail="Submission is still a draft")
    if record["status"] == "submitted":
        record["status"] = "withdrawn"
        record["withdrawn_at"] = timestamp()
        log.info("submission_withdrawn id=%s", sid)
    return summary(record)


@app.put("/submissions/{sid}/sharing")
def set_sharing(
    sid: int, body: SharingChoice, x_user_id: str | None = Header(default=None)
):
    record = find(sid, current_user(x_user_id))
    previous = record["sharing_choice"]
    record["sharing_choice"] = body.choice
    log.info("sharing_updated id=%s", sid)
    if body.choice is True and previous is not True and record["status"] == "submitted":
        dispatch(record)
    return summary(record)


@app.get("/me/data")
def my_data(x_user_id: str | None = Header(default=None)):
    user_id = current_user(x_user_id)
    owned = [
        record for record in app.state.submissions.values()
        if record["user_id"] == user_id
    ]
    destinations = sorted({
        event["partner"]
        for record in owned
        for event in record["partner_dispatches"]
    })
    # The overview omits dispatch history even though it is still stored.
    records = [
        {key: value for key, value in record.items() if key != "partner_dispatches"}
        for record in owned
    ]
    return {"submissions": records, "destinations": destinations}
