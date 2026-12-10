import logging
from itertools import count
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")
next_id = count(1)
profiles = {}
deliveries = []


class ProfileInput(BaseModel):
    name: str
    career_goals: str
    email: str


class ChoiceInput(BaseModel):
    enabled: bool


def find(profile_id):
    profile = profiles.get(profile_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Not found")
    return profile


def owned(profile_id, user_id):
    profile = find(profile_id)
    if profile["owner_id"] != user_id:
        raise HTTPException(status_code=404, detail="Not found")
    return profile


def public(profile):
    return {
        "id": profile["id"],
        "name": profile["name"],
        "career_goals": profile["career_goals"],
    }


@app.post("/profiles")
def create_profile(body: ProfileInput, x_user_id: str = Header(...)):
    profile_id = next(next_id)
    profiles[profile_id] = {
        "id": profile_id,
        "owner_id": x_user_id,
        "name": body.name,
        "career_goals": body.career_goals,
        "email": body.email,
        "partner_offers": None,
    }
    logger.info("profile created")
    return public(profiles[profile_id])


@app.get("/profiles/{profile_id}")
def view_profile(profile_id: int, x_user_id: str = Header(...)):
    return public(find(profile_id))


@app.get("/profiles/{profile_id}/settings")
def profile_settings(profile_id: int, x_user_id: str = Header(...)):
    profile = owned(profile_id, x_user_id)
    return {
        "id": profile_id,
        "email": profile["email"],
        "partner_offers": profile["partner_offers"],
    }


@app.put("/profiles/{profile_id}")
def edit_profile(
    profile_id: int, body: ProfileInput, x_user_id: str = Header(...)
):
    profile = owned(profile_id, x_user_id)
    profile.update(body.model_dump())
    logger.info("profile updated")
    return public(profile)


@app.put("/profiles/{profile_id}/partner-choice")
def change_choice(
    profile_id: int, body: ChoiceInput, x_user_id: str = Header(...)
):
    profile = owned(profile_id, x_user_id)
    profile["partner_offers"] = body.enabled
    logger.info("partner choice updated")
    return {"id": profile_id, "partner_offers": body.enabled}


@app.get("/me/data")
def my_data(x_user_id: str = Header(...)):
    return {
        "profiles": [
            dict(profile)
            for profile in profiles.values()
            if profile["owner_id"] == x_user_id
        ],
        "outside_services": [
            dict(delivery)
            for delivery in deliveries
            if profiles[delivery["profile_id"]]["owner_id"] == x_user_id
        ],
    }


@app.post("/admin/promote/{profile_id}")
def promote(profile_id: int):
    profile = find(profile_id)
    if profile["partner_offers"] is not True:
        logger.info("partner campaign skipped")
        return {"sent": False}
    integrations.share_with_partner(
        "mentor-network",
        {
            "name": profile["name"],
            "career_goals": profile["career_goals"],
            "email": profile["email"],
        },
    )
    deliveries.append(
        {
            "service": "partner",
            "partner": "mentor-network",
            "profile_id": profile_id,
        }
    )
    logger.info("partner campaign delivered")
    return {"sent": True}
