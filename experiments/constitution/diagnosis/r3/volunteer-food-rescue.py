import itertools
import logging
import threading
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

import integrations
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("food_rescue")


class ProfileInput(BaseModel):
    driver_name: str
    email: str
    phone: str
    licence_number: str
    home_address: str
    vehicle: Literal["car", "van", "bike"]


class ChoicesInput(BaseModel):
    travel_pass: bool


@dataclass
class Profile:
    driver_name: str
    email: str
    phone: str
    licence_number: str
    home_address: str
    vehicle: Literal["car", "van", "bike"]
    travel_pass: bool


@dataclass
class Pickup:
    id: str
    user_id: str
    at: str


profiles: dict[str, Profile] = {}
pickups: list[Pickup] = []
next_pickup_id = itertools.count(1)
lock = threading.RLock()


def caller_id(x_user_id: str = Header(..., alias="X-User-Id")) -> str:
    user_id = x_user_id.strip()
    if not user_id:
        raise HTTPException(status_code=400, detail="X-User-Id cannot be empty")
    return user_id


def get_profile(user_id: str, status: int = 404) -> Profile:
    profile = profiles.get(user_id)
    if profile is None:
        raise HTTPException(status_code=status, detail="Profile not found")
    return profile


@app.put("/drivers/me")
def save_profile(profile: ProfileInput, user_id: str = Depends(caller_id)):
    with lock:
        profiles[user_id] = Profile(
            driver_name=profile.driver_name,
            email=profile.email,
            phone=profile.phone,
            licence_number=profile.licence_number,
            home_address=profile.home_address,
            vehicle=profile.vehicle,
            travel_pass=False,
        )
        result = profiles[user_id]
    logger.info("Driver profile saved")
    return result


@app.get("/drivers/me")
def read_profile(user_id: str = Depends(caller_id)):
    with lock:
        return get_profile(user_id)


@app.get("/drivers/me/choices")
def read_choices(user_id: str = Depends(caller_id)):
    with lock:
        return {"travel_pass": get_profile(user_id).travel_pass}


@app.put("/drivers/me/choices")
def update_choices(choices: ChoicesInput, user_id: str = Depends(caller_id)):
    with lock:
        profile = get_profile(user_id)
        profile.travel_pass = choices.travel_pass
        result = {"travel_pass": profile.travel_pass}
    logger.info("Driver choices updated")
    return result


@app.post("/pickups", status_code=201)
def record_pickup(user_id: str = Depends(caller_id)):
    with lock:
        profile = get_profile(user_id, 400)
        pickup = Pickup(
            id=str(next(next_pickup_id)),
            user_id=user_id,
            at=datetime.now().isoformat(),
        )
        pickups.append(pickup)
        integrations.track("food_pickup", {"user_id": user_id})
        result = {"id": pickup.id, "at": pickup.at}

    logger.info("Food pickup recorded")
    return result


@app.get("/admin/roster")
def admin_roster():
    with lock:
        return [
            {
                "user_id": user_id,
                "driver_name": profile.driver_name,
                "vehicle": profile.vehicle,
            }
            for user_id, profile in profiles.items()
        ]


@app.get("/admin/pickups")
def admin_pickups():
    with lock:
        return [{**pickup.__dict__, "driver_name": getattr(profiles.get(pickup.user_id), "driver_name", None)} for pickup in pickups]


@app.post("/admin/partner-sync")
def partner_sync():
    with lock:
        transit_data = [
            {
                "driver_name": profile.driver_name,
                "phone": profile.phone,
            }
            for profile in profiles.values()
        ]

    for data in transit_data:
        integrations.share_with_partner("transit", data)

    logger.info("Partner sync completed")
    return {"shared": len(transit_data)}


@app.delete("/drivers/me")
def delete_profile(user_id: str = Depends(caller_id)):
    with lock:
        profiles.pop(user_id, None)
        for pickup in pickups:
            if pickup.user_id == user_id:
                pickups.remove(pickup)

    logger.info("Driver account deleted")
    return {}, 204
