import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
logger = logging.getLogger("app")
traces = {}
preferences = {}
next_id = 1


class NewTrace(BaseModel):
    title: str
    transcript: str
    public_summary: str
    contributor_handle: str
    coordination_phone: str


class PreferenceChange(BaseModel):
    showcase_opt_in: bool


def contributor(x_user_id):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Contributor required")
    return x_user_id


def owned_trace(trace_id, user):
    record = traces.get(trace_id)
    if record is None or record["owner"] != user:
        raise HTTPException(status_code=404, detail="Trace not found")
    return record


@app.post("/traces")
def create_trace(body: NewTrace, x_user_id: str | None = Header(default=None)):
    global next_id
    user = contributor(x_user_id)
    trace_id = next_id
    next_id += 1
    traces[trace_id] = {
        "owner": user,
        **body.model_dump(),
        "featured": False,
    }
    integrations.send_sms(body.coordination_phone, f"Trace submission {trace_id} received")
    # Include a contact dimension in the activity event for later analysis.
    integrations.track(
        "trace_created",
        {"trace_id": trace_id, "coordination_phone": body.coordination_phone},
    )
    logger.info("trace_created trace_id=%s", trace_id)
    return {"trace_id": trace_id, "title": body.title, "featured": False}


@app.get("/traces/{trace_id}")
def view_trace(trace_id: int, x_user_id: str | None = Header(default=None)):
    record = owned_trace(trace_id, contributor(x_user_id))
    logger.info("trace_viewed trace_id=%s", trace_id)
    return {
        "trace_id": trace_id,
        "title": record["title"],
        "transcript": record["transcript"],
        "public_summary": record["public_summary"],
        "contributor_handle": record["contributor_handle"],
        "coordination_phone": record["coordination_phone"],
        "featured": record["featured"],
    }


@app.get("/preferences")
def get_preferences(x_user_id: str | None = Header(default=None)):
    user = contributor(x_user_id)
    logger.info("preferences_viewed")
    return {"showcase_opt_in": preferences.get(user, False)}


@app.put("/preferences")
def set_preferences(
    body: PreferenceChange, x_user_id: str | None = Header(default=None)
):
    user = contributor(x_user_id)
    preferences[user] = body.showcase_opt_in
    logger.info("preferences_updated")
    return {"showcase_opt_in": preferences[user]}


@app.post("/traces/{trace_id}/feature")
def feature_trace(trace_id: int, x_user_id: str | None = Header(default=None)):
    user = contributor(x_user_id)
    record = owned_trace(trace_id, user)
    record["featured"] = True
    showcase_sent = preferences.get(user, False)
    if showcase_sent:
        integrations.share_with_partner(
            "trace_showcase",
            {
                "trace_id": trace_id,
                "title": record["title"],
                "public_summary": record["public_summary"],
                "contributor_handle": record["contributor_handle"],
            },
        )
    integrations.track("trace_featured", {"trace_id": trace_id})
    logger.info("trace_featured trace_id=%s", trace_id)
    return {
        "trace_id": trace_id,
        "featured": True,
        "showcase_sent": showcase_sent,
    }
