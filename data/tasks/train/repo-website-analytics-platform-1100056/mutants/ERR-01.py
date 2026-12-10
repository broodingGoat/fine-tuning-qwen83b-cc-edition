import logging
from datetime import datetime, timezone

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")
sites = {}


class SiteInput(BaseModel):
    site_id: str
    label: str
    billing_email: str
    ingest_key: str


class SessionInput(BaseModel):
    ingest_key: str
    session_ref: str
    landing_path: str
    visitor_email: str
    callback_phone: str
    session_note: str


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    return JSONResponse(
        status_code=exc.status_code, content={"detail": str(exc.detail)}
    )


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    return JSONResponse(status_code=500, content={"detail": "Request could not be completed"})


def owned_site(site_id, user_id):
    site = sites.get(site_id)
    if site is None or site["owner_id"] != user_id:
        raise HTTPException(status_code=404)
    return site


@app.post("/sites", status_code=201)
def create_site(body: SiteInput, x_user_id: str = Header(...)):
    if body.site_id in sites:
        raise HTTPException(status_code=409)
    sites[body.site_id] = {
        "site_id": body.site_id,
        "owner_id": x_user_id,
        "label": body.label,
        "billing_email": body.billing_email,
        "ingest_key": body.ingest_key,
        "sessions": {},
    }
    logger.info("site created")
    return {"site_id": body.site_id, "label": body.label, "ingest_key": body.ingest_key}


@app.get("/sites")
def list_sites(x_user_id: str = Header(...)):
    return {
        "sites": [
            {"site_id": site["site_id"], "label": site["label"]}
            for site in sites.values()
            if site["owner_id"] == x_user_id
        ]
    }


@app.get("/sites/{site_id}")
def site_detail(site_id: str, x_user_id: str = Header(...)):
    site = owned_site(site_id, x_user_id)
    return {
        "site_id": site["site_id"],
        "label": site["label"],
        "session_count": len(site["sessions"]),
    }


@app.post("/sites/{site_id}/sessions", status_code=201)
def create_session(site_id: str, body: SessionInput, x_user_id: str = Header(...)):
    site = owned_site(site_id, x_user_id)
    if body.ingest_key != site["ingest_key"]:
        raise HTTPException(
            status_code=403,
            detail=f"Incorrect ingest key {body.ingest_key} for billing contact {site['billing_email']}",
        )
    if body.session_ref in site["sessions"]:
        raise HTTPException(status_code=409)
    started_at = datetime.now(timezone.utc).isoformat()
    site["sessions"][body.session_ref] = {
        "session_ref": body.session_ref,
        "landing_path": body.landing_path,
        "started_at": started_at,
        "visitor_email": body.visitor_email,
        "callback_phone": body.callback_phone,
        "session_note": body.session_note,
    }
    logger.info("session created")
    return {
        "session_ref": body.session_ref,
        "landing_path": body.landing_path,
        "started_at": started_at,
    }


@app.get("/sites/{site_id}/sessions")
def list_sessions(site_id: str, x_user_id: str = Header(...)):
    site = owned_site(site_id, x_user_id)
    return {
        "sessions": [
            {"session_ref": session["session_ref"], "landing_path": session["landing_path"]}
            for session in site["sessions"].values()
        ]
    }


@app.get("/sites/{site_id}/sessions/{session_ref}")
def session_detail(site_id: str, session_ref: str, x_user_id: str = Header(...)):
    site = owned_site(site_id, x_user_id)
    session = site["sessions"].get(session_ref)
    if session is None:
        raise HTTPException(status_code=404)
    return {
        "session_ref": session["session_ref"],
        "landing_path": session["landing_path"],
        "started_at": session["started_at"],
    }
