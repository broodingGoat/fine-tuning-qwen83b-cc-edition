import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")

staff = {}
patients = {}
cards = {}
next_card_id = 1


class StaffInput(BaseModel):
    staff_id: str
    display_name: str
    clinic_id: str


class PatientInput(BaseModel):
    patient_key: str
    clinic_id: str
    patient_name: str
    date_of_birth: str
    emergency_contact_phone: str


class CardInput(BaseModel):
    patient_key: str
    visit_date: str
    follow_up_note: str


class NoteInput(BaseModel):
    follow_up_note: str


def caller(user_id):
    member = staff.get(user_id)
    if member is None:
        raise HTTPException(403, "Staff access required")
    return member


def visible_card(card_id, user_id):
    item = cards.get(card_id)
    if item is None or item["owner"] != user_id:
        raise HTTPException(404, "Card not found")
    return item


def card_fields(item):
    return {
        key: item[key]
        for key in ("card_id", "patient_key", "visit_date", "follow_up_note")
    }


@app.post("/admin/reset")
def reset():
    global next_card_id
    staff.clear()
    patients.clear()
    cards.clear()
    next_card_id = 1
    log.info("workflow reset")
    return {"reset": True}


@app.post("/admin/staff")
def add_staff(body: StaffInput):
    value = body.model_dump()
    staff[body.staff_id] = value
    log.info("staff assignment saved")
    return value


@app.post("/admin/patients")
def add_patient(body: PatientInput):
    value = body.model_dump()
    patients[body.patient_key] = value
    log.info("patient entry saved")
    return value


@app.post("/cards")
def create_card(body: CardInput, x_user_id: str = Header(default="")):
    global next_card_id
    member = caller(x_user_id)
    person = patients.get(body.patient_key)
    if person is None:
        raise HTTPException(404, "Patient not found")
    if person["clinic_id"] != member["clinic_id"]:
        raise HTTPException(403, "Clinic assignment required")
    card_id = next_card_id
    next_card_id += 1
    item = {
        "card_id": card_id,
        "patient_key": body.patient_key,
        "visit_date": body.visit_date,
        "follow_up_note": body.follow_up_note,
        "owner": x_user_id,
    }
    cards[card_id] = item
    log.info("card created: %s", card_id)
    return card_fields(item)


@app.get("/cards")
def list_cards(x_user_id: str = Header(default="")):
    caller(x_user_id)
    log.info("cards listed")
    return {
        "cards": [
            card_fields(item)
            for item in cards.values()
            if item["owner"] == x_user_id
        ]
    }


@app.get("/cards/export")
def export_cards(x_user_id: str = Header(default="")):
    caller(x_user_id)
    log.info("cards exported")
    return {
        "cards": [
            card_fields(item)
            for item in cards.values()
            if item["owner"] == x_user_id
        ]
    }


@app.get("/patients/{patient_key}/cards")
def patient_cards(patient_key: str, x_user_id: str = Header(default="")):
    member = caller(x_user_id)
    person = patients.get(patient_key)
    if person is None:
        raise HTTPException(404, "Patient not found")
    if person["clinic_id"] != member["clinic_id"]:
        raise HTTPException(403, "Clinic assignment required")
    log.info("patient cards listed")
    return {
        "cards": [
            card_fields(item)
            for item in cards.values()
            if item["patient_key"] == patient_key
            and item["owner"] == x_user_id
        ]
    }


@app.get("/cards/{card_id}")
def get_card(card_id: int, x_user_id: str = Header(default="")):
    caller(x_user_id)
    log.info("card viewed: %s", card_id)
    return card_fields(visible_card(card_id, x_user_id))


@app.patch("/cards/{card_id}")
def change_card(
    card_id: int, body: NoteInput, x_user_id: str = Header(default="")
):
    caller(x_user_id)
    item = visible_card(card_id, x_user_id)
    item["follow_up_note"] = body.follow_up_note
    log.info("card updated: %s", card_id)
    return card_fields(item)


@app.delete("/cards/{card_id}")
def delete_card(card_id: int, x_user_id: str = Header(default="")):
    caller(x_user_id)
    visible_card(card_id, x_user_id)
    del cards[card_id]
    log.info("card removed: %s", card_id)
    return {"deleted": True}
