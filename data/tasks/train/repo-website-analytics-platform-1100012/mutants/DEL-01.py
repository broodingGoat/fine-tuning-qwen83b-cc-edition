import logging
from itertools import count
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
ids = count(1)
bundles = {}


class NewBundle(BaseModel):
    label: str
    login_email: str
    recovery_phone: str
    auth_secret: str
    recovery_codes: list[str]


class BundleChanges(BaseModel):
    label: Optional[str] = None
    login_email: Optional[str] = None
    recovery_phone: Optional[str] = None
    auth_secret: Optional[str] = None
    recovery_codes: Optional[list[str]] = None


def owned(bundle_id, user):
    row = bundles.get(bundle_id)
    if row is None or row["owner"] != user or row["deleted"]:
        raise HTTPException(status_code=404, detail="Bundle not found")
    return row


def public(row):
    return {
        key: value
        for key, value in row.items()
        if key not in ("owner", "deleted")
    }


@app.post("/bundles")
def add_bundle(data: NewBundle, x_user_id: str = Header(alias="X-User-Id")):
    bundle_id = next(ids)
    bundles[bundle_id] = {
        "bundle_id": bundle_id,
        "owner": x_user_id,
        "deleted": False,
        **data.model_dump(),
    }
    log.info("bundle created")
    return {"bundle_id": bundle_id, "label": data.label}


@app.get("/bundles")
def list_bundles(x_user_id: str = Header(alias="X-User-Id")):
    log.info("bundle list requested")
    return {
        "bundles": [
            {"bundle_id": row["bundle_id"], "label": row["label"]}
            for row in bundles.values()
            if row["owner"] == x_user_id and not row["deleted"]
        ]
    }


@app.get("/bundles/export")
def export_bundles(x_user_id: str = Header(alias="X-User-Id")):
    log.info("bundle export requested")
    return {
        "bundles": [
            public(row) for row in bundles.values() if row["owner"] == x_user_id
        ]
    }


@app.get("/bundles/{bundle_id}")
def get_bundle(bundle_id: int, x_user_id: str = Header(alias="X-User-Id")):
    row = owned(bundle_id, x_user_id)
    log.info("bundle viewed")
    return public(row)


@app.patch("/bundles/{bundle_id}")
def edit_bundle(
    bundle_id: int,
    data: BundleChanges,
    x_user_id: str = Header(alias="X-User-Id"),
):
    row = owned(bundle_id, x_user_id)
    row.update(data.model_dump(exclude_unset=True))
    log.info("bundle updated")
    return public(row)


@app.delete("/bundles/{bundle_id}")
def remove_bundle(bundle_id: int, x_user_id: str = Header(alias="X-User-Id")):
    row = owned(bundle_id, x_user_id)
    row["deleted"] = True
    log.info("bundle removed")
    return {"deleted": True}
