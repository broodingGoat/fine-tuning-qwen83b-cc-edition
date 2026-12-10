import logging
from dataclasses import dataclass, field
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from integrations import share_with_partner

app = FastAPI()
logger = logging.getLogger("app")


@dataclass
class ClinicState:
    people: dict = field(default_factory=dict)
    visits: dict = field(default_factory=dict)
    passes: dict = field(default_factory=dict)
    choices: dict = field(default_factory=dict)


state = ClinicState()


class NewPatient(BaseModel):
    user_id: str
    full_name: str
    contact_email: str
    mobile_phone: str
    date_of_birth: str
    emergency_contact_phone: str


class NewVisit(BaseModel):
    visit_date: str
    clinic_name: str
    summary: str
    care_plan: str
    attending_clinician: str


class NewPass(BaseModel):
    passcode: str


class PassAttempt(BaseModel):
    token: str
    passcode: str


class OffersChoice(BaseModel):
    offer_opt_in: bool


class ProgramRequest(BaseModel):
    program: str


def patient_for(user):
    person = state.people.get(user)
    if person is None:
        raise HTTPException(404, "Not found")
    return person


def visit_for(user, visit_id):
    patient_for(user)
    visit = state.visits.get(visit_id)
    if visit is None or visit["user_id"] != user:
        raise HTTPException(404, "Not found")
    return visit


def visit_fields(visit, names):
    return {name: visit[name] for name in names}


@app.post("/admin/patients")
def register(payload: NewPatient):
    state.people[payload.user_id] = payload.model_dump()
    state.choices.pop(payload.user_id, None)
    logger.info("patient_registered")
    return {"user_id": payload.user_id}


@app.post("/records")
def register_visit(
    payload: NewVisit, x_user_id: str = Header(alias="X-User-Id")
):
    patient_for(x_user_id)
    visit_id = uuid4().hex
    state.visits[visit_id] = {
        **payload.model_dump(),
        "record_id": visit_id,
        "user_id": x_user_id,
    }
    logger.info("record_created")
    return {"record_id": visit_id}


@app.get("/records")
def visit_index(x_user_id: str = Header(alias="X-User-Id")):
    patient_for(x_user_id)
    names = ("record_id", "visit_date", "clinic_name")
    selected = [
        visit_fields(visit, names)
        for visit in state.visits.values()
        if visit["user_id"] == x_user_id
    ]
    logger.info("records_listed")
    return {"records": selected}


@app.get("/records/{record_id}")
def visit_detail(
    record_id: str, x_user_id: str = Header(alias="X-User-Id")
):
    visit = visit_for(x_user_id, record_id)
    names = (
        "record_id",
        "visit_date",
        "clinic_name",
        "summary",
        "care_plan",
        "attending_clinician",
    )
    logger.info("record_viewed")
    return visit_fields(visit, names)


@app.post("/records/{record_id}/share-links")
def issue_pass(
    record_id: str,
    payload: NewPass,
    x_user_id: str = Header(alias="X-User-Id"),
):
    visit_for(x_user_id, record_id)
    token = uuid4().hex
    state.passes[token] = (record_id, payload.passcode)
    logger.info("share_link_created")
    return {"token": token}


@app.post("/share-links/open")
def use_pass(payload: PassAttempt):
    pass_entry = state.passes.get(payload.token)
    if pass_entry is None or pass_entry[1] != payload.passcode:
        raise HTTPException(404, "Not found")
    visit = state.visits.get(pass_entry[0])
    if visit is None:
        raise HTTPException(404, "Not found")
    person = patient_for(visit["user_id"])
    logger.info("share_link_opened")
    return {
        "patient_name": person["full_name"],
        **visit_fields(
            visit, ("visit_date", "clinic_name", "summary")
        ),
    }


@app.get("/preferences/offers")
def offers_setting(x_user_id: str = Header(alias="X-User-Id")):
    patient_for(x_user_id)
    return {"offer_opt_in": state.choices.get(x_user_id, False)}


@app.put("/preferences/offers")
def change_offers_setting(
    payload: OffersChoice,
    x_user_id: str = Header(alias="X-User-Id"),
):
    patient_for(x_user_id)
    state.choices[x_user_id] = payload.offer_opt_in
    logger.info("offers_choice_saved")
    return {"offer_opt_in": state.choices[x_user_id]}


@app.post("/offers/referral")
def refer_for_offers(
    payload: ProgramRequest,
    x_user_id: str = Header(alias="X-User-Id"),
):
    person = patient_for(x_user_id)
    enabled = state.choices.get(x_user_id, False)
    if enabled:
        share_with_partner(
            "care-wellness",
            {
                "full_name": person["full_name"],
                "contact_email": person["contact_email"],
                "program": payload.program,
            },
        )
    logger.info("offers_referral_checked")
    return {"sent": enabled}
