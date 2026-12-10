import logging
from collections import defaultdict
from dataclasses import dataclass
from itertools import count
from threading import RLock

import integrations
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")


class NewVisit(BaseModel):
    visitor_key: str
    page_path: str
    visited_at: str
    referrer: str
    campaign_tag: str


class ForwardingChoice(BaseModel):
    analytics_enabled: bool


@dataclass
class StoredVisit:
    number: int
    owner: str
    details: NewVisit

    def timeline_entry(self):
        return {
            "visit_id": self.number,
            "page_path": self.details.page_path,
            "visited_at": self.details.visited_at,
        }


class MemoryStore:
    def __init__(self):
        self.guard = RLock()
        self.numbers = count(1)
        self.by_account = defaultdict(list)
        self.choice = {}

    def add(self, owner, details):
        with self.guard:
            visit = StoredVisit(next(self.numbers), owner, details)
            self.by_account[owner].append(visit)
            enabled = self.choice.get(owner, False)
            return visit, enabled

    def timeline(self, owner):
        with self.guard:
            return [item.timeline_entry() for item in self.by_account.get(owner, ())]

    def all_visits(self):
        with self.guard:
            return [item for group in self.by_account.values() for item in group]


store = MemoryStore()


def caller(x_user_id: str | None = Header(default=None, alias="X-User-Id")):
    if not x_user_id:
        raise HTTPException(401, "Account header required")
    return x_user_id


@app.post("/visits")
def record_visit(body: NewVisit, owner: str = Depends(caller)):
    visit, enabled = store.add(owner, body)
    log.info("Recorded visit %s", visit.number)
    if enabled:
        integrations.track(
            "page_view",
            properties={
                "visitor_key": body.visitor_key,
                "page_path": body.page_path,
                "visited_at": body.visited_at,
            },
        )
    return visit.timeline_entry()


@app.get("/visits")
def timeline(owner: str = Depends(caller)):
    entries = store.timeline(owner)
    log.info("Read visit timeline")
    return {"visits": entries}


@app.get("/preferences")
def read_choice(owner: str = Depends(caller)):
    with store.guard:
        enabled = store.choice.get(owner, False)
    log.info("Read forwarding choice")
    return {"analytics_enabled": enabled}


@app.post("/preferences")
def update_choice(body: ForwardingChoice, owner: str = Depends(caller)):
    with store.guard:
        store.choice[owner] = body.analytics_enabled
    log.info("Updated forwarding choice")
    return {"analytics_enabled": body.analytics_enabled}


@app.get("/admin/overview")
def staff_overview():
    items = store.all_visits()
    totals = defaultdict(int)
    for item in items:
        totals[item.details.page_path] += 1
    log.info("Read staff overview")
    return {
        "total_visits": len(items),
        "page_counts": [
            {"page_path": path, "views": totals[path]} for path in sorted(totals)
        ],
    }
