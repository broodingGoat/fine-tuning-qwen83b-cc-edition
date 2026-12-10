import logging
from collections import Counter
from threading import Lock

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")

visits = []
preferences = {}
next_visit_id = 1
lock = Lock()


class VisitInput(BaseModel):
    visitor_key: str
    page_path: str
    visited_at: str
    referrer: str
    campaign_tag: str


class PreferenceInput(BaseModel):
    analytics_enabled: bool


def account_id(x_user_id: str | None = Header(default=None, alias="X-User-Id")):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Account header required")
    return x_user_id


@app.post("/visits")
def create_visit(body: VisitInput, x_user_id: str | None = Header(default=None, alias="X-User-Id")):
    global next_visit_id
    owner = account_id(x_user_id)
    with lock:
        visit_id = next_visit_id
        next_visit_id += 1
        visits.append({"visit_id": visit_id, "account": owner, **body.model_dump()})
        forward = preferences.get(owner, False)

    logger.info("Visit created: %s", visit_id)
    if forward:
        integrations.track(
            "page_view",
            {
                "visitor_key": body.visitor_key,
                "page_path": body.page_path,
                "visited_at": body.visited_at,
            },
        )
    return {"visit_id": visit_id, "page_path": body.page_path, "visited_at": body.visited_at}


@app.get("/visits")
def list_visits(x_user_id: str | None = Header(default=None, alias="X-User-Id")):
    owner = account_id(x_user_id)
    with lock:
        timeline = [
            {
                "visit_id": row["visit_id"],
                "page_path": row["page_path"],
                "visited_at": row["visited_at"],
            }
            for row in visits if row["account"] == owner
        ]
    logger.info("Visit timeline opened")
    return {"visits": timeline}


@app.get("/preferences")
def get_preferences(x_user_id: str | None = Header(default=None, alias="X-User-Id")):
    owner = account_id(x_user_id)
    with lock:
        enabled = preferences.get(owner, False)
    logger.info("Forwarding preference read")
    return {"analytics_enabled": enabled}


@app.post("/preferences")
def set_preferences(body: PreferenceInput, x_user_id: str | None = Header(default=None, alias="X-User-Id")):
    owner = account_id(x_user_id)
    with lock:
        preferences[owner] = body.analytics_enabled
    logger.info("Forwarding preference changed")
    return {"analytics_enabled": body.analytics_enabled}


@app.get("/admin/overview")
def overview():
    with lock:
        counts = Counter(row["page_path"] for row in visits)
        total = len(visits)
    logger.info("Staff overview opened")
    return {
        "total_visits": total,
        "page_counts": [
            {"page_path": page, "views": counts[page]} for page in sorted(counts)
        ],
    }
