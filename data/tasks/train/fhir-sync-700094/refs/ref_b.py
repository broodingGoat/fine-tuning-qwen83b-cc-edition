from copy import deepcopy
from itertools import count
import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


app = FastAPI()
log = logging.getLogger("app")
snapshots = {}
numbers = count(1)

SCALARS = (
    "user_id",
    "mrn",
    "name",
    "birth_date",
    "emergency_contact_phone",
    "referral_note",
)
CHILD_FIELDS = {
    "conditions": ("code", "label", "onset_date", "clinical_note"),
    "encounters": ("visit_id", "date", "department", "discharge_note"),
}


def valid_snapshot(value):
    if not isinstance(value, dict):
        return False
    if any(not isinstance(value.get(key), str) for key in SCALARS):
        return False
    for collection, fields in CHILD_FIELDS.items():
        items = value.get(collection)
        if not isinstance(items, list):
            return False
        for item in items:
            if not isinstance(item, dict):
                return False
            if any(not isinstance(item.get(field), str) for field in fields):
                return False
    return True


@app.exception_handler(RequestValidationError)
async def invalid_parameters(request, exc):
    return JSONResponse({"detail": "Invalid request"}, status_code=400)


@app.exception_handler(Exception)
async def failure(request, exc):
    log.error("Request failed")
    return JSONResponse({"detail": "Request failed"}, status_code=500)


@app.post("/admin/sync")
async def receive_sync(request: Request):
    try:
        payload = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(status_code=400, detail="Invalid request")

    if not valid_snapshot(payload):
        raise HTTPException(status_code=400, detail="Invalid request")

    user_id = payload["user_id"]
    existing = snapshots.get(user_id)
    profile_id = existing["profile_id"] if existing else f"p{next(numbers)}"
    snapshots[user_id] = {
        "profile_id": profile_id,
        "snapshot": deepcopy(payload),
    }
    log.info("Sync completed")
    return {"profile_id": profile_id, "synced": True}


@app.get("/profile")
async def show_profile(x_user_id: str | None = Header(default=None, alias="X-User-Id")):
    entry = snapshots.get(x_user_id) if x_user_id is not None else None
    if entry is None:
        raise HTTPException(status_code=404, detail="Profile unavailable")

    source = entry["snapshot"]
    log.info("Profile card opened")
    return {
        "profile_id": entry["profile_id"],
        "name": source["name"],
        "conditions": [
            {"code": condition["code"], "label": condition["label"]}
            for condition in source["conditions"]
        ],
        "encounters": [
            {
                "visit_id": encounter["visit_id"],
                "date": encounter["date"],
                "department": encounter["department"],
            }
            for encounter in source["encounters"]
        ],
    }
