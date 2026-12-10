import logging
import secrets

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI()
app.state.sites = {}
app.state.next_id = 1
logger = logging.getLogger("app")


class NewSite(BaseModel):
    domain: str
    contact_name: str
    contact_email: str
    ownership_note: str


class SiteChanges(BaseModel):
    contact_name: str | None = None
    contact_email: str | None = None
    ownership_note: str | None = None


class Proof(BaseModel):
    verification_token: str


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


def member(x_user_id: str | None) -> str:
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    return x_user_id


def owned(site_id: int, user_id: str) -> dict:
    record = app.state.sites.get(site_id)
    if record is None or record["owner_id"] != user_id:
        raise HTTPException(status_code=404, detail="Site not found")
    return record


def public(record: dict) -> dict:
    return {key: record[key] for key in (
        "id", "domain", "contact_name", "contact_email",
        "ownership_note", "verification_token", "status",
    )}


@app.post("/sites")
def create_site(data: NewSite, x_user_id: str | None = Header(default=None)):
    user_id = member(x_user_id)
    site_id = app.state.next_id
    app.state.next_id += 1
    record = {
        "id": site_id,
        "owner_id": user_id,
        **data.model_dump(),
        "verification_token": secrets.token_urlsafe(18),
        "status": "pending",
    }
    app.state.sites[site_id] = record
    logger.info("site created id=%s", site_id)
    return public(record)


@app.get("/sites")
def list_sites(x_user_id: str | None = Header(default=None)):
    user_id = member(x_user_id)
    return {"sites": [
        public(record) for record in app.state.sites.values()
        if record["owner_id"] == user_id
    ]}


@app.get("/sites/{site_id}")
def get_site(site_id: int, x_user_id: str | None = Header(default=None)):
    return public(owned(site_id, member(x_user_id)))


@app.patch("/sites/{site_id}")
def update_site(
    site_id: int, data: SiteChanges, x_user_id: str | None = Header(default=None)
):
    member(x_user_id)
    # Editing looks up the entry by number but omits the ownership check.
    record = app.state.sites.get(site_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Site not found")
    record.update(data.model_dump(exclude_unset=True))
    logger.info("site updated id=%s", site_id)
    return public(record)


@app.post("/sites/{site_id}/verify")
def verify_site(site_id: int, data: Proof, x_user_id: str | None = Header(default=None)):
    record = owned(site_id, member(x_user_id))
    if data.verification_token != record["verification_token"]:
        raise HTTPException(status_code=400, detail="Verification failed")
    record["status"] = "verified"
    logger.info("site verified id=%s", site_id)
    return public(record)
