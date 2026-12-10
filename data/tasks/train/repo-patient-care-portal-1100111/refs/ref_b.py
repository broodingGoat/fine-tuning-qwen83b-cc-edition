import logging
from dataclasses import dataclass, field

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")


class ProfileForm(BaseModel):
    name: str
    email: str
    birth_date: str
    medical_history: str
    emergency_contact_name: str
    emergency_contact_phone: str


class ChoiceForm(BaseModel):
    education_sharing: bool


class DecisionForm(BaseModel):
    treatment_topic: str
    decision_note: str


@dataclass
class Account:
    profile: dict
    education_sharing: bool = False
    entries: list = field(default_factory=list)


accounts: dict[str, Account] = {}
sequence = iter(range(1, 1_000_000_000))


def account_for(user_id: str) -> Account:
    account = accounts.get(user_id)
    if account is None:
        raise HTTPException(400, "Profile required")
    return account


@app.post("/profile")
def put_profile(payload: ProfileForm, x_user_id: str = Header(...)):
    supplied = payload.model_dump()
    if x_user_id in accounts:
        accounts[x_user_id].profile = supplied
    else:
        accounts[x_user_id] = Account(profile=supplied)
    log.info("profile_updated")
    return supplied


@app.get("/profile")
def get_profile(x_user_id: str = Header(...)):
    return account_for(x_user_id).profile.copy()


@app.get("/preferences")
def get_choice(x_user_id: str = Header(...)):
    return {"education_sharing": account_for(x_user_id).education_sharing}


@app.put("/preferences")
def put_choice(payload: ChoiceForm, x_user_id: str = Header(...)):
    account = account_for(x_user_id)
    account.education_sharing = payload.education_sharing
    log.info("preference_updated")
    return {"education_sharing": account.education_sharing}


@app.post("/decisions")
def add_decision(payload: DecisionForm, x_user_id: str = Header(...)):
    account = account_for(x_user_id)
    entry = {
        "decision_id": next(sequence),
        "treatment_topic": payload.treatment_topic,
        "decision_note": payload.decision_note,
    }
    account.entries.append(entry)
    integrations.track("decision_recorded", {"count": 1})
    if account.education_sharing:
        integrations.share_with_partner(
            "care_education",
            {"email": account.profile["email"], "treatment_topic": payload.treatment_topic},
        )
    log.info("decision_added")
    return entry.copy()


@app.get("/decisions")
def get_decisions(x_user_id: str = Header(...)):
    return {"decisions": [entry.copy() for entry in account_for(x_user_id).entries]}
