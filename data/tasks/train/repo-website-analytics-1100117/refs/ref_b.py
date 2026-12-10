import itertools
import logging

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
events = logging.getLogger("app")
site_numbers = itertools.count(1)
visit_numbers = itertools.count(1)
accounts = {}
activity = {}


class SiteInput(BaseModel):
    site_name: str
    admin_email: str
    account_password: str


class SettingsInput(BaseModel):
    admin_email: str
    account_password: str


class VisitInput(BaseModel):
    visitor_key: str
    landing_path: str
    visited_at: str
    visitor_note: str


def caller(x_user_id: str = Header(...)):
    return x_user_id


def require_site(site_id: int, user: str):
    account = accounts.get(site_id)
    if account is None or account["created_by"] != user:
        raise HTTPException(404, "Site not found")
    return account


@app.post("/sites")
def register(payload: SiteInput, user: str = Depends(caller)):
    number = next(site_numbers)
    accounts[number] = {
        "created_by": user,
        "name": payload.site_name,
        "email": payload.admin_email,
        "password": payload.account_password,
    }
    activity[number] = []
    events.info("site_created")
    return {
        "site_id": number,
        "site_name": payload.site_name,
        "admin_email": payload.admin_email,
    }


@app.get("/sites/{site_id}")
def overview(site_id: int, user: str = Depends(caller)):
    account = require_site(site_id, user)
    events.info("site_viewed")
    return {
        "site_id": site_id,
        "site_name": account["name"],
        "admin_email": account["email"],
        "visit_count": len(activity[site_id]),
    }


@app.patch("/sites/{site_id}")
def settings(site_id: int, payload: SettingsInput, user: str = Depends(caller)):
    account = require_site(site_id, user)
    account.update(email=payload.admin_email, password=payload.account_password)
    events.info("site_settings_changed")
    return {"site_id": site_id, "admin_email": account["email"]}


@app.post("/sites/{site_id}/visits")
def add_activity(site_id: int, payload: VisitInput, user: str = Depends(caller)):
    require_site(site_id, user)
    number = next(visit_numbers)
    activity[site_id].append({
        "visit_id": number,
        "visitor_key": payload.visitor_key,
        "landing_path": payload.landing_path,
        "visited_at": payload.visited_at,
        "visitor_note": payload.visitor_note,
    })
    events.info("visit_recorded")
    return {"visit_id": number, "site_id": site_id}


@app.get("/sites/{site_id}/visits")
def activity_feed(site_id: int, user: str = Depends(caller)):
    require_site(site_id, user)
    events.info("visits_viewed")
    return {"visits": list(activity[site_id])}
