import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
sites = {}
next_site_id = 1
next_visit_id = 1


class NewSite(BaseModel):
    site_name: str
    admin_email: str
    account_password: str


class Credentials(BaseModel):
    admin_email: str
    account_password: str


class NewVisit(BaseModel):
    visitor_key: str
    landing_path: str
    visited_at: str
    visitor_note: str


def owned_site(site_id, user_id):
    site = sites.get(site_id)
    if site is None or site["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Site not found")
    return site


@app.post("/sites")
def create_site(data: NewSite, x_user_id: str = Header(...)):
    global next_site_id
    site_id = next_site_id
    next_site_id += 1
    sites[site_id] = {
        "owner": x_user_id,
        "site_name": data.site_name,
        "admin_email": data.admin_email,
        "account_password": data.account_password,
        "visits": [],
    }
    logger.info("site_created")
    return {
        "site_id": site_id,
        "site_name": data.site_name,
        "admin_email": data.admin_email,
    }


@app.get("/sites/{site_id}")
def get_site(site_id: int, x_user_id: str = Header(...)):
    site = owned_site(site_id, x_user_id)
    logger.info("site_viewed")
    return {
        "site_id": site_id,
        "site_name": site["site_name"],
        "admin_email": site["admin_email"],
        "visit_count": len(site["visits"]),
    }


@app.patch("/sites/{site_id}")
def change_credentials(site_id: int, data: Credentials, x_user_id: str = Header(...)):
    site = owned_site(site_id, x_user_id)
    site["admin_email"] = data.admin_email
    site["account_password"] = data.account_password
    logger.info("site_settings_changed")
    return {"site_id": site_id, "admin_email": site["admin_email"]}


@app.post("/sites/{site_id}/visits")
def record_visit(site_id: int, data: NewVisit, x_user_id: str = Header(...)):
    global next_visit_id
    site = owned_site(site_id, x_user_id)
    visit_id = next_visit_id
    next_visit_id += 1
    site["visits"].append({"visit_id": visit_id, **data.model_dump()})
    logger.info("visit_recorded")
    return {"visit_id": visit_id, "site_id": site_id}


@app.get("/sites/{site_id}/visits")
def list_visits(site_id: int, x_user_id: str = Header(...)):
    # The feed checks that the site exists but omits the ownership check.
    site = sites.get(site_id)
    if site is None:
        raise HTTPException(status_code=404, detail="Site not found")
    logger.info("visits_viewed")
    return {"visits": list(site["visits"])}
