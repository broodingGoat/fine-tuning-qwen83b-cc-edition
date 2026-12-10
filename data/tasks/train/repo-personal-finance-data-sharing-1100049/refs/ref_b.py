import itertools
import logging
from dataclasses import dataclass
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from integrations import share_with_partner


app = FastAPI()
log = logging.getLogger("app")
ids = itertools.count(1)
records = {}


class GrantInput(BaseModel):
    institution: str
    account_label: str
    account_ref: str
    contact_email: str


class RevokeInput(BaseModel):
    reason: str
    revoked_at: str


class OffersInput(BaseModel):
    offers_enabled: bool


@dataclass
class Grant:
    grant_id: int
    owner: str
    institution: str
    account_label: str
    account_ref: str
    contact_email: str
    status: str = "active"
    revocation_reason: Optional[str] = None
    revoked_at: Optional[str] = None
    offers_enabled: Optional[bool] = None

    def detail(self):
        return {
            "grant_id": self.grant_id,
            "institution": self.institution,
            "account_label": self.account_label,
            "account_ref": self.account_ref,
            "contact_email": self.contact_email,
            "status": self.status,
            "revocation_reason": self.revocation_reason,
            "revoked_at": self.revoked_at,
        }

    def offer_view(self):
        return {
            "grant_id": self.grant_id,
            "offers_enabled": self.offers_enabled,
        }


def find_for_user(grant_id, user_id):
    record = records.get(grant_id)
    if record is None or record.owner != user_id:
        raise HTTPException(404, "Grant not found")
    return record


@app.post("/access-grants", status_code=201)
def create(data: GrantInput, user_id: str = Header(..., alias="X-User-Id")):
    grant_id = next(ids)
    records[grant_id] = Grant(
        grant_id=grant_id,
        owner=user_id,
        institution=data.institution,
        account_label=data.account_label,
        account_ref=data.account_ref,
        contact_email=data.contact_email,
    )
    log.info("created grant %d", grant_id)
    return {"grant_id": grant_id, "status": "active"}


@app.get("/access-grants/{grant_id}")
def detail(grant_id: int, user_id: str = Header(..., alias="X-User-Id")):
    record = find_for_user(grant_id, user_id)
    log.info("viewed grant %d", grant_id)
    return record.detail()


@app.post("/access-grants/{grant_id}/revoke")
def revoke(
    grant_id: int,
    data: RevokeInput,
    user_id: str = Header(..., alias="X-User-Id"),
):
    record = find_for_user(grant_id, user_id)
    record.status = "revoked"
    record.revocation_reason = data.reason
    record.revoked_at = data.revoked_at
    log.info("revoked grant %d", grant_id)
    return {
        "grant_id": grant_id,
        "status": record.status,
        "revocation_reason": record.revocation_reason,
        "revoked_at": record.revoked_at,
    }


@app.get("/access-grants/{grant_id}/offers")
def offer_setting(
    grant_id: int, user_id: str = Header(..., alias="X-User-Id")
):
    record = find_for_user(grant_id, user_id)
    log.info("viewed offer setting for grant %d", grant_id)
    return record.offer_view()


@app.put("/access-grants/{grant_id}/offers")
def update_offer_setting(
    grant_id: int,
    data: OffersInput,
    user_id: str = Header(..., alias="X-User-Id"),
):
    record = find_for_user(grant_id, user_id)
    record.offers_enabled = data.offers_enabled
    log.info("updated offer setting for grant %d", grant_id)
    return record.offer_view()


@app.post("/admin/offers/run")
def offer_job():
    selected = [
        record
        for record in records.values()
        if record.status == "active" and record.offers_enabled is True
    ]
    for record in selected:
        share_with_partner(
            "budget-offers",
            {
                "grant_id": record.grant_id,
                "institution": record.institution,
                "account_label": record.account_label,
            },
        )
    result = [record.grant_id for record in selected]
    log.info("completed offer job with %d candidates", len(result))
    return {"shared_grant_ids": result, "count": len(result)}
