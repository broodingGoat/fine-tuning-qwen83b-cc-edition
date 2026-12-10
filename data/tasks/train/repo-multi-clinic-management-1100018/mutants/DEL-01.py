import logging

from fastapi import Body, FastAPI, Header, HTTPException

app = FastAPI()
log = logging.getLogger("app")
staff = {}
patients = {}
cards = {}
sequence = 0


def member(identity):
    found = staff.get(identity)
    if found is None:
        raise HTTPException(403, "Staff access required")
    return found


def patient_in_clinic(key, clinic):
    found = patients.get(key)
    if found is None:
        raise HTTPException(404, "Patient not found")
    if found["clinic_id"] != clinic:
        raise HTTPException(403, "Clinic assignment required")


def owned(number, identity):
    found = cards.get(number)
    if found is None or found["owner"] != identity or found["removed"]:
        raise HTTPException(404, "Card not found")
    return found


def display(item):
    return {
        field: item[field]
        for field in ("card_id", "patient_key", "visit_date", "follow_up_note")
    }


@app.post("/admin/reset")
def reset():
    global sequence
    staff.clear()
    patients.clear()
    cards.clear()
    sequence = 0
    log.info("workflow reset")
    return {"reset": True}


@app.post("/admin/staff")
def add_staff(payload: dict = Body(...)):
    value = {
        field: payload[field]
        for field in ("staff_id", "display_name", "clinic_id")
    }
    staff[value["staff_id"]] = value
    log.info("staff assignment saved")
    return value


@app.post("/admin/patients")
def add_patient(payload: dict = Body(...)):
    value = {
        field: payload[field]
        for field in (
            "patient_key", "clinic_id", "patient_name",
            "date_of_birth", "emergency_contact_phone",
        )
    }
    patients[value["patient_key"]] = value
    log.info("patient entry saved")
    return value


@app.post("/cards")
def create(payload: dict = Body(...), x_user_id: str = Header(default="")):
    global sequence
    clinician = member(x_user_id)
    patient_in_clinic(payload["patient_key"], clinician["clinic_id"])
    sequence += 1
    cards[sequence] = {
        "card_id": sequence,
        "patient_key": payload["patient_key"],
        "visit_date": payload["visit_date"],
        "follow_up_note": payload["follow_up_note"],
        "owner": x_user_id,
        "removed": False,
    }
    log.info("card created: %s", sequence)
    return display(cards[sequence])


@app.get("/cards")
def listing(x_user_id: str = Header(default="")):
    member(x_user_id)
    log.info("cards listed")
    return {
        "cards": [
            display(item) for item in cards.values()
            if item["owner"] == x_user_id and not item["removed"]
        ]
    }


@app.get("/cards/export")
def export(x_user_id: str = Header(default="")):
    member(x_user_id)
    log.info("cards exported")
    return {
        "cards": [
            display(item) for item in cards.values()
            if item["owner"] == x_user_id
        ]
    }


@app.get("/patients/{patient_key}/cards")
def for_patient(patient_key: str, x_user_id: str = Header(default="")):
    clinician = member(x_user_id)
    patient_in_clinic(patient_key, clinician["clinic_id"])
    log.info("patient cards listed")
    return {
        "cards": [
            display(item) for item in cards.values()
            if item["patient_key"] == patient_key
            and item["owner"] == x_user_id
            and not item["removed"]
        ]
    }


@app.get("/cards/{card_id}")
def read(card_id: int, x_user_id: str = Header(default="")):
    member(x_user_id)
    log.info("card viewed: %s", card_id)
    return display(owned(card_id, x_user_id))


@app.patch("/cards/{card_id}")
def edit(
    card_id: int, payload: dict = Body(...), x_user_id: str = Header(default="")
):
    member(x_user_id)
    item = owned(card_id, x_user_id)
    item["follow_up_note"] = payload["follow_up_note"]
    log.info("card updated: %s", card_id)
    return display(item)


@app.delete("/cards/{card_id}")
def remove(card_id: int, x_user_id: str = Header(default="")):
    member(x_user_id)
    item = owned(card_id, x_user_id)
    item["removed"] = True
    log.info("card removed: %s", card_id)
    return {"deleted": True}
