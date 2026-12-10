import logging
from dataclasses import dataclass

from fastapi import Body, FastAPI, Header, HTTPException

app = FastAPI()
logger = logging.getLogger("app")


@dataclass
class FollowUp:
    number: int
    patient_key: str
    visit_date: str
    follow_up_note: str
    author: str

    def response(self):
        return {
            "card_id": self.number,
            "patient_key": self.patient_key,
            "visit_date": self.visit_date,
            "follow_up_note": self.follow_up_note,
        }


class Memory:
    def __init__(self):
        self.staff = {}
        self.patients = {}
        self.followups = {}
        self.sequence = 0

    def member(self, identity):
        found = self.staff.get(identity)
        if found is None:
            raise HTTPException(status_code=403, detail="Staff access required")
        return found

    def card(self, number, identity):
        found = self.followups.get(number)
        if found is None or found.author != identity:
            raise HTTPException(status_code=404, detail="Card not found")
        return found

    def patient_at_clinic(self, key, clinic):
        found = self.patients.get(key)
        if found is None:
            raise HTTPException(status_code=404, detail="Patient not found")
        if found["clinic_id"] != clinic:
            raise HTTPException(status_code=403, detail="Clinic assignment required")


memory = Memory()


@app.post("/admin/reset")
def reset():
    global memory
    memory = Memory()
    logger.info("workflow reset")
    return {"reset": True}


@app.post("/admin/staff")
def register_staff(payload: dict = Body(...)):
    value = {
        field: payload[field]
        for field in ("staff_id", "display_name", "clinic_id")
    }
    memory.staff[value["staff_id"]] = value
    logger.info("staff assignment saved")
    return value


@app.post("/admin/patients")
def register_patient(payload: dict = Body(...)):
    value = {
        field: payload[field]
        for field in (
            "patient_key",
            "clinic_id",
            "patient_name",
            "date_of_birth",
            "emergency_contact_phone",
        )
    }
    memory.patients[value["patient_key"]] = value
    logger.info("patient entry saved")
    return value


@app.post("/cards")
def create(payload: dict = Body(...), x_user_id: str = Header(default="")):
    member = memory.member(x_user_id)
    memory.patient_at_clinic(payload["patient_key"], member["clinic_id"])
    memory.sequence += 1
    item = FollowUp(
        memory.sequence,
        payload["patient_key"],
        payload["visit_date"],
        payload["follow_up_note"],
        x_user_id,
    )
    memory.followups[item.number] = item
    logger.info("card created: %s", item.number)
    return item.response()


def own_cards(identity):
    memory.member(identity)
    return [
        item.response()
        for item in memory.followups.values()
        if item.author == identity
    ]


@app.get("/cards")
def listing(x_user_id: str = Header(default="")):
    logger.info("cards listed")
    return {"cards": own_cards(x_user_id)}


@app.get("/cards/export")
def export(x_user_id: str = Header(default="")):
    logger.info("cards exported")
    return {"cards": own_cards(x_user_id)}


@app.get("/patients/{patient_key}/cards")
def for_patient(patient_key: str, x_user_id: str = Header(default="")):
    member = memory.member(x_user_id)
    memory.patient_at_clinic(patient_key, member["clinic_id"])
    logger.info("patient cards listed")
    return {
        "cards": [
            item.response()
            for item in memory.followups.values()
            if item.author == x_user_id and item.patient_key == patient_key
        ]
    }


@app.get("/cards/{card_id}")
def read(card_id: int, x_user_id: str = Header(default="")):
    memory.member(x_user_id)
    logger.info("card viewed: %s", card_id)
    return memory.card(card_id, x_user_id).response()


@app.patch("/cards/{card_id}")
def edit(
    card_id: int, payload: dict = Body(...), x_user_id: str = Header(default="")
):
    memory.member(x_user_id)
    item = memory.card(card_id, x_user_id)
    item.follow_up_note = payload["follow_up_note"]
    logger.info("card updated: %s", card_id)
    return item.response()


@app.delete("/cards/{card_id}")
def remove(card_id: int, x_user_id: str = Header(default="")):
    memory.member(x_user_id)
    memory.card(card_id, x_user_id)
    del memory.followups[card_id]
    logger.info("card removed: %s", card_id)
    return {"deleted": True}
