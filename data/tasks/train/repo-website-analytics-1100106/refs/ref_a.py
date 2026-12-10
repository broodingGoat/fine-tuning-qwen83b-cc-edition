import logging
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
app.state.sites = {}
app.state.pageviews = {}
app.state.events = {}


class SiteInput(BaseModel):
    domain: str
    owner_email: str
    contact_phone: str


class PageInput(BaseModel):
    path: str
    visitor_token: str
    viewed_at: str


class EventInput(BaseModel):
    event_name: str
    visitor_token: str
    occurred_at: str


def user_id(x_user_id: str | None):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="User header required")
    return x_user_id


def owned_site(site_id: str, x_user_id: str | None):
    user = user_id(x_user_id)
    site = app.state.sites.get(site_id)
    if site is None or site["owner_id"] != user:
        raise HTTPException(status_code=404, detail="Site not found")
    return site


def public_site(site):
    return {key: site[key] for key in ("site_id", "domain", "owner_email", "contact_phone")}


@app.post("/sites")
def create_site(body: SiteInput, x_user_id: str | None = Header(default=None)):
    owner = user_id(x_user_id)
    site_id = str(uuid4())
    app.state.sites[site_id] = {
        "site_id": site_id,
        "owner_id": owner,
        **body.model_dump(),
    }
    log.info("site created %s", site_id)
    return {"site_id": site_id, "domain": body.domain}


@app.get("/sites")
def list_sites(x_user_id: str | None = Header(default=None)):
    owner = user_id(x_user_id)
    return {"sites": [public_site(site) for site in app.state.sites.values()
                      if site["owner_id"] == owner]}


@app.get("/sites/{site_id}")
def get_site(site_id: str, x_user_id: str | None = Header(default=None)):
    return public_site(owned_site(site_id, x_user_id))


@app.post("/sites/{site_id}/pageviews")
def add_pageview(site_id: str, body: PageInput, x_user_id: str | None = Header(default=None)):
    owned_site(site_id, x_user_id)
    pageview_id = str(uuid4())
    page = {"pageview_id": pageview_id, "site_id": site_id, **body.model_dump()}
    app.state.pageviews[pageview_id] = page
    log.info("pageview added %s", pageview_id)
    return {"pageview_id": pageview_id, "site_id": site_id, "path": body.path}


@app.post("/sites/{site_id}/events")
def add_event(site_id: str, body: EventInput, x_user_id: str | None = Header(default=None)):
    owned_site(site_id, x_user_id)
    event_id = str(uuid4())
    event = {"event_id": event_id, "site_id": site_id, **body.model_dump()}
    app.state.events[event_id] = event
    log.info("event added %s", event_id)
    return {"event_id": event_id, "site_id": site_id, "event_name": body.event_name}


@app.get("/sites/{site_id}/activity")
def site_activity(site_id: str, x_user_id: str | None = Header(default=None)):
    owned_site(site_id, x_user_id)
    return {
        "site_id": site_id,
        "pageviews": [p.copy() for p in app.state.pageviews.values() if p["site_id"] == site_id],
        "events": [e.copy() for e in app.state.events.values() if e["site_id"] == site_id],
    }


@app.delete("/sites/{site_id}")
def delete_site(site_id: str, x_user_id: str | None = Header(default=None)):
    owned_site(site_id, x_user_id)
    del app.state.sites[site_id]
    for store in (app.state.pageviews, app.state.events):
        for record_id in [key for key, record in store.items() if record["site_id"] == site_id]:
            del store[record_id]
    log.info("site deleted %s", site_id)
    return {"site_id": site_id, "deleted": True}


@app.get("/admin/activity")
def admin_activity():
    return {
        "pageviews": [p.copy() for p in app.state.pageviews.values()],
        "events": [e.copy() for e in app.state.events.values()],
    }
