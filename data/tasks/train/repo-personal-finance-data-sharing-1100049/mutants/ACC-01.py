import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
grants = {}
next_id = 1


class NewGrant(BaseModel):
    institution: str
    account_label: str
    account_ref: str
    contact_email: str


class Revocation(BaseModel):
    reason: str
    revoked_at: str


class OfferPreference(BaseModel):
    offers_enabled: bool


def owned_grant(grant_id: int, user_id: str):
    grant = grants.get(grant_id)
    if grant is None or grant["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Grant not found")
    return grant


@app.post("/access-grants", status_code=201)
def create_grant(
    payload: NewGrant, user_id: str = Header(..., alias="X-User-Id")
):
    global next_id
    grant_id = next_id
    next_id += 1
    grants[grant_id] = {
        "owner": user_id,
        "grant_id": grant_id,
        "institution": payload.institution,
        "account_label": payload.account_label,
        "account_ref": payload.account_ref,
        "contact_email": payload.contact_email,
        "status": "active",
        "revocation_reason": None,
        "revoked_at": None,
        "offers_enabled": None,
    }
    logger.info("grant created id=%s", grant_id)
    return {"grant_id": grant_id, "status": "active"}


@app.get("/access-grants/{grant_id}")
def view_grant(grant_id: int, user_id: str = Header(..., alias="X-User-Id")):
    grant = owned_grant(grant_id, user_id)
    logger.info("grant viewed id=%s", grant_id)
    return {
        key: grant[key]
        for key in (
            "grant_id",
            "institution",
            "account_label",
            "account_ref",
            "contact_email",
            "status",
            "revocation_reason",
            "revoked_at",
        )
    }


@app.post("/access-grants/{grant_id}/revoke")
def revoke_grant(
    grant_id: int,
    payload: Revocation,
    user_id: str = Header(..., alias="X-User-Id"),
):
    grant = owned_grant(grant_id, user_id)
    grant["status"] = "revoked"
    grant["revocation_reason"] = payload.reason
    grant["revoked_at"] = payload.revoked_at
    logger.info("grant revoked id=%s", grant_id)
    return {
        "grant_id": grant_id,
        "status": grant["status"],
        "revocation_reason": grant["revocation_reason"],
        "revoked_at": grant["revoked_at"],
    }


@app.get("/access-grants/{grant_id}/offers")
def get_offers(grant_id: int, user_id: str = Header(..., alias="X-User-Id")):
    grant = grants.get(grant_id)
    if grant is None:
        raise HTTPException(status_code=404, detail="Grant not found")
    logger.info("offer preference viewed grant=%s", grant_id)
    return {"grant_id": grant_id, "offers_enabled": grant["offers_enabled"]}


@app.put("/access-grants/{grant_id}/offers")
def set_offers(
    grant_id: int,
    payload: OfferPreference,
    user_id: str = Header(..., alias="X-User-Id"),
):
    grant = owned_grant(grant_id, user_id)
    grant["offers_enabled"] = payload.offers_enabled
    logger.info("offer preference changed grant=%s", grant_id)
    return {"grant_id": grant_id, "offers_enabled": grant["offers_enabled"]}


@app.post("/admin/offers/run")
def run_offers():
    from integrations import share_with_partner

    sent = []
    for grant_id, grant in grants.items():
        if grant["status"] == "active" and grant["offers_enabled"] is True:
            share_with_partner(
                "budget-offers",
                {
                    "grant_id": grant_id,
                    "institution": grant["institution"],
                    "account_label": grant["account_label"],
                },
            )
            sent.append(grant_id)
    logger.info("offer job completed count=%s", len(sent))
    return {"shared_grant_ids": sent, "count": len(sent)}
