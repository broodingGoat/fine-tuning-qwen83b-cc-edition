import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")
profiles = {}
preferences = {}
decisions = {}
next_decision_id = 1


class ProfileInput(BaseModel):
    name: str
    email: str
    birth_date: str
    medical_history: str
    emergency_contact_name: str
    emergency_contact_phone: str


class PreferenceInput(BaseModel):
    education_sharing: bool


class DecisionInput(BaseModel):
    treatment_topic: str
    decision_note: str


def require_profile(user):
    if user not in profiles:
        raise HTTPException(status_code=400, detail="Profile required")


@app.post("/profile")
def save_profile(body: ProfileInput, x_user_id: str = Header(...)):
    profiles[x_user_id] = body.model_dump()
    logger.info("profile_saved")
    return profiles[x_user_id]


@app.get("/profile")
def read_profile(x_user_id: str = Header(...)):
    require_profile(x_user_id)
    return profiles[x_user_id]


@app.get("/preferences")
def read_preferences(x_user_id: str = Header(...)):
    require_profile(x_user_id)
    return {"education_sharing": preferences.get(x_user_id, False)}


@app.put("/preferences")
def save_preferences(body: PreferenceInput, x_user_id: str = Header(...)):
    require_profile(x_user_id)
    preferences[x_user_id] = body.education_sharing
    logger.info("education_preference_saved")
    return {"education_sharing": preferences[x_user_id]}


@app.post("/decisions")
def record_decision(body: DecisionInput, x_user_id: str = Header(...)):
    global next_decision_id
    require_profile(x_user_id)
    item = {"decision_id": next_decision_id, **body.model_dump()}
    next_decision_id += 1
    decisions.setdefault(x_user_id, []).append(item)
    integrations.track("decision_recorded", {"count": 1})
    if preferences.get(x_user_id, False):
        integrations.share_with_partner(
            "care_education",
            {
                "email": profiles[x_user_id]["email"],
                "treatment_topic": item["treatment_topic"],
                "emergency_contact_phone": profiles[x_user_id][
                    "emergency_contact_phone"
                ],
            },
        )
    logger.info("decision_recorded")
    return item


@app.get("/decisions")
def list_decisions(x_user_id: str = Header(...)):
    require_profile(x_user_id)
    return {"decisions": decisions.get(x_user_id, [])}
