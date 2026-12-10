import logging
from uuid import uuid4

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")
app.state.sites = {}
app.state.pageviews = {}
app.state.events = {}


class NewSite(BaseModel):
    domain: str
    owner_email: str
    contact_phone: str


class NewPageview(BaseModel):
    path: str
    visitor_token: str
    viewed_at: str


class NewEvent(BaseModel):
    event_name: str
    visitor_token: str
    occurred_at: str


def caller(x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        raise HTTPException(401, "User header required")
    return x_user_id


def website(site_id, caller_id):
    record = app.state.sites.get(site_id)
    if record is None or record["owner"] != caller_id:
        raise HTTPException(404, "Site not found")
    return record


def site_view(record):
    return {
        "site_id": record["site_id"],
        "domain": record["domain"],
        "owner_email": record["owner_email"],
        "contact_phone": record["contact_phone"],
    }


def records_for(site_id):
    return (
        [dict(p) for p in app.state.pageviews.values() if p["site_id"] == site_id],
        [dict(e) for e in app.state.events.values() if e["site_id"] == site_id],
    )


@app.post("/sites")
def register(data: NewSite, who: str = Depends(caller)):
    site_id = str(uuid4())
    app.state.sites[site_id] = {"owner": who, "site_id": site_id, **data.model_dump()}
    logger.info("registered site %s", site_id)
    return {"site_id": site_id, "domain": data.domain}


@app.get("/sites")
def mine(who: str = Depends(caller)):
    return {"sites": [site_view(record) for record in app.state.sites.values()
                      if record["owner"] == who]}


@app.get("/sites/{site_id}")
def show(site_id: str, who: str = Depends(caller)):
    return site_view(website(site_id, who))


@app.post("/sites/{site_id}/pageviews")
def pageview(site_id: str, data: NewPageview, who: str = Depends(caller)):
    website(site_id, who)
    key = str(uuid4())
    app.state.pageviews[key] = {"pageview_id": key, "site_id": site_id, **data.model_dump()}
    logger.info("recorded pageview %s", key)
    return {"pageview_id": key, "site_id": site_id, "path": data.path}


@app.post("/sites/{site_id}/events")
def event(site_id: str, data: NewEvent, who: str = Depends(caller)):
    website(site_id, who)
    key = str(uuid4())
    app.state.events[key] = {"event_id": key, "site_id": site_id, **data.model_dump()}
    logger.info("recorded event %s", key)
    return {"event_id": key, "site_id": site_id, "event_name": data.event_name}


@app.get("/sites/{site_id}/activity")
def activity(site_id: str, who: str = Depends(caller)):
    website(site_id, who)
    pages, events = records_for(site_id)
    return {"site_id": site_id, "pageviews": pages, "events": events}


@app.delete("/sites/{site_id}")
def remove(site_id: str, who: str = Depends(caller)):
    website(site_id, who)
    app.state.sites.pop(site_id)
    app.state.pageviews = {
        key: value for key, value in app.state.pageviews.items()
        if value["site_id"] != site_id
    }
    app.state.events = {
        key: value for key, value in app.state.events.items()
        if value["site_id"] != site_id
    }
    logger.info("removed site %s", site_id)
    return {"site_id": site_id, "deleted": True}


@app.get("/admin/activity")
def inventory():
    return {
        "pageviews": list(app.state.pageviews.values()),
        "events": list(app.state.events.values()),
    }
