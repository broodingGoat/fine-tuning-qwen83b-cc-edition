import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
events = logging.getLogger("app")


class PatientInput(BaseModel):
    user_id: str
    full_name: str
    email: str
    emergency_contact_phone: str


class VisitInput(BaseModel):
    visit_date: str
    discharge_summary: str
    care_plan: str


class PlanInput(BaseModel):
    care_plan: str


class ChoiceInput(BaseModel):
    rehab_sharing: bool


class PartnerInput(BaseModel):
    partner: str


@dataclass
class Visit:
    number: int
    owner: str
    visit_date: str
    discharge_summary: str
    care_plan: str

    def display(self):
        return {
            "record_id": self.number,
            "visit_date": self.visit_date,
            "discharge_summary": self.discharge_summary,
            "care_plan": self.care_plan,
        }

    def preview(self):
        return {
            "record_id": self.number,
            "visit_date": self.visit_date,
            "discharge_summary": self.discharge_summary,
        }


class Portal:
    def __init__(self):
        self.people = {}
        self.visits = {}
        self.sharing = {}
        self.counter = 0

    def identify(self, header):
        if header is None or header not in self.people:
            raise HTTPException(401, "Unknown caller")
        return header

    def visit_for(self, number, header):
        user = self.identify(header)
        visit = self.visits.get(number)
        if visit is None or visit.owner != user:
            raise HTTPException(404, "Record not found")
        return user, visit

    def create_visit(self, header, fields):
        user = self.identify(header)
        self.counter += 1
        visit = Visit(
            self.counter,
            user,
            fields.visit_date,
            fields.discharge_summary,
            fields.care_plan,
        )
        self.visits[visit.number] = visit
        return visit


portal = Portal()


@app.post("/admin/patients")
def register(data: PatientInput):
    if data.user_id in portal.people:
        raise HTTPException(409, "Patient already exists")
    portal.people[data.user_id] = {
        "full_name": data.full_name,
        "email": data.email,
        "emergency_contact_phone": data.emergency_contact_phone,
    }
    events.info("patient registered")
    return {"user_id": data.user_id}


@app.post("/records")
def create(data: VisitInput, x_user_id: str | None = Header(None)):
    visit = portal.create_visit(x_user_id, data)
    events.info("visit recorded")
    return visit.display()


@app.get("/records/{record_id}")
def read(record_id: int, x_user_id: str | None = Header(None)):
    _, visit = portal.visit_for(record_id, x_user_id)
    events.info("visit opened")
    return visit.display()


@app.patch("/records/{record_id}")
def revise(record_id: int, data: PlanInput, x_user_id: str | None = Header(None)):
    _, visit = portal.visit_for(record_id, x_user_id)
    visit.care_plan = data.care_plan
    events.info("plan revised")
    return visit.display()


@app.get("/records/{record_id}/share-preview")
def share_preview(record_id: int, x_user_id: str | None = Header(None)):
    _, visit = portal.visit_for(record_id, x_user_id)
    events.info("preview opened")
    return visit.preview()


@app.get("/sharing-choice")
def read_sharing(x_user_id: str | None = Header(None)):
    user = portal.identify(x_user_id)
    events.info("choice opened")
    return {"rehab_sharing": portal.sharing.get(user, False)}


@app.put("/sharing-choice")
def revise_sharing(data: ChoiceInput, x_user_id: str | None = Header(None)):
    user = portal.identify(x_user_id)
    portal.sharing[user] = data.rehab_sharing
    events.info("choice revised")
    return {"rehab_sharing": data.rehab_sharing}


@app.post("/records/{record_id}/send-to-rehab")
def deliver(
    record_id: int, data: PartnerInput, x_user_id: str | None = Header(None)
):
    user, visit = portal.visit_for(record_id, x_user_id)
    approved = portal.sharing.get(user, False)
    if approved:
        person = portal.people[user]
        integrations.share_with_partner(
            data.partner,
            {
                "full_name": person["full_name"],
                "email": person["email"],
                "discharge_summary": visit.discharge_summary,
            },
        )
    events.info("rehab action completed")
    return {"record_id": record_id, "sent": approved}
