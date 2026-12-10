import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field


app = FastAPI()
log = logging.getLogger("app")
profiles = {}
kits = {}
next_kit_id = 1


class ProfileInput(BaseModel):
    display_name: str
    email: str
    birth_date: str
    emergency_contact_phone: str


class KitInput(BaseModel):
    kit_label: str
    kit_count: int = Field(ge=0)
    storage_note: str


class KitUpdate(BaseModel):
    kit_count: int = Field(ge=0)
    storage_note: str


def summary(entry):
    return {
        "kit_id": entry["kit_id"],
        "kit_label": entry["kit_label"],
        "kit_count": entry["kit_count"],
    }


def owned_kit(kit_id, user_id):
    entry = kits.get(kit_id)
    if entry is None or entry["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Kit entry not found")
    return entry


@app.post("/profile")
def create_profile(data: ProfileInput, x_user_id: str = Header()):
    if x_user_id in profiles:
        raise HTTPException(status_code=409, detail="Profile already exists")
    profiles[x_user_id] = data.model_dump()
    log.info("profile_created")
    return {"display_name": data.display_name, "email": data.email}


@app.get("/profile")
def get_profile(x_user_id: str = Header()):
    person = profiles.get(x_user_id)
    if person is None:
        raise HTTPException(status_code=404, detail="Profile not found")
    log.info("profile_viewed")
    return {"display_name": person["display_name"], "email": person["email"]}


@app.post("/kits")
def create_kit(data: KitInput, x_user_id: str = Header()):
    global next_kit_id
    if x_user_id not in profiles:
        raise HTTPException(status_code=404, detail="Profile not found")
    kit_id = next_kit_id
    next_kit_id += 1
    entry = {"kit_id": kit_id, "owner": x_user_id, **data.model_dump()}
    kits[kit_id] = entry
    log.info("kit_created id=%s", kit_id)
    return summary(entry)


@app.get("/kits")
def list_kits(x_user_id: str = Header()):
    log.info("kits_listed")
    return [summary(entry) for entry in kits.values() if entry["owner"] == x_user_id]


@app.get("/kits/{kit_id}")
def get_kit(kit_id: int, x_user_id: str = Header()):
    entry = owned_kit(kit_id, x_user_id)
    log.info("kit_viewed id=%s", kit_id)
    return summary(entry)


@app.get("/kits/{kit_id}/storage")
def get_storage(kit_id: int, x_user_id: str = Header()):
    entry = kits.get(kit_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Kit entry not found")
    log.info("kit_storage_viewed id=%s", kit_id)
    return {"kit_id": kit_id, "storage_note": entry["storage_note"]}


@app.patch("/kits/{kit_id}")
def update_kit(kit_id: int, data: KitUpdate, x_user_id: str = Header()):
    entry = owned_kit(kit_id, x_user_id)
    entry.update(data.model_dump())
    log.info("kit_updated id=%s", kit_id)
    return summary(entry)
