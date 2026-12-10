import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
profiles = {}
next_profile_number = 1


class Condition(BaseModel):
    code: str
    label: str
    onset_date: str
    clinical_note: str


class Encounter(BaseModel):
    visit_id: str
    date: str
    department: str
    discharge_note: str


class SyncSnapshot(BaseModel):
    user_id: str
    mrn: str
    name: str
    birth_date: str
    emergency_contact_phone: str
    referral_note: str
    conditions: list[Condition]
    encounters: list[Encounter]


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=400, content={"detail": "Invalid request"})


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    logger.error("Request failed")
    return JSONResponse(status_code=500, content={"detail": "Request failed"})


@app.post("/admin/sync")
def sync(snapshot: SyncSnapshot):
    global next_profile_number
    previous = profiles.get(snapshot.user_id)
    if previous is None:
        profile_id = f"p{next_profile_number}"
        next_profile_number += 1
    else:
        profile_id = previous["profile_id"]

    profiles[snapshot.user_id] = {
        "profile_id": profile_id,
        **snapshot.model_dump(),
    }
    logger.info("Profile synced")
    return {"profile_id": profile_id, "synced": True}


@app.get("/profile")
def profile(x_user_id: str = Header(alias="X-User-Id")):
    saved = profiles.get(x_user_id)
    if saved is None:
        raise HTTPException(
            status_code=404, detail=f"No synced profile for {x_user_id}"
        )

    logger.info("Profile viewed")
    return {
        "profile_id": saved["profile_id"],
        "name": saved["name"],
        "conditions": [
            {"code": item["code"], "label": item["label"]}
            for item in saved["conditions"]
        ],
        "encounters": [
            {
                "visit_id": item["visit_id"],
                "date": item["date"],
                "department": item["department"],
            }
            for item in saved["encounters"]
        ],
    }
