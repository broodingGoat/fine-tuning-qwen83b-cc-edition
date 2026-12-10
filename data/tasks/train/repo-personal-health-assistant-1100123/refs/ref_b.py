import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")
ANSWER = "Follow the directions on your medication label; ask your pharmacist if unsure."
MED_FIELDS = (
    "name", "strength", "directions", "prescriber_name",
    "pharmacy_phone", "refill_contact_email", "note",
)


class NewMedication(BaseModel):
    name: str
    strength: str
    directions: str
    prescriber_name: str
    pharmacy_phone: str
    refill_contact_email: str
    note: str


class NewDirections(BaseModel):
    directions: str


class NewQuestion(BaseModel):
    question: str


class Store:
    def __init__(self):
        self.meds = {}
        self.chats = {}
        self.next_med = 1
        self.next_chat = 1

    def med(self, number, user):
        entry = self.meds.get(number)
        if not entry or entry["user"] != user:
            raise HTTPException(404, "Medication not found")
        return entry

    def chat(self, number, user):
        entry = self.chats.get(number)
        if not entry or entry["user"] != user:
            raise HTTPException(404, "Question not found")
        return entry


store = Store()


def summary(number, entry):
    return {"id": number, "name": entry["name"], "strength": entry["strength"]}


def chat_result(number, entry):
    return {
        "id": number, "medication_id": entry["medication_id"],
        "question": entry["question"], "answer": entry["answer"],
    }


@app.post("/medications")
def add_medication(body: NewMedication, x_user_id: str = Header(...)):
    number = store.next_med
    store.next_med += 1
    entry = body.model_dump()
    entry["user"] = x_user_id
    store.meds[number] = entry
    logger.info("medication saved")
    return summary(number, entry)


@app.get("/medications")
def medication_list(x_user_id: str = Header(...)):
    return {"medications": [
        summary(number, entry)
        for number, entry in store.meds.items()
        if entry["user"] == x_user_id
    ]}


@app.get("/medications/{medication_id}")
def medication_detail(medication_id: int, x_user_id: str = Header(...)):
    entry = store.med(medication_id, x_user_id)
    return {"id": medication_id, **{field: entry[field] for field in MED_FIELDS}}


@app.patch("/medications/{medication_id}/dose")
def change_dose(medication_id: int, body: NewDirections, x_user_id: str = Header(...)):
    entry = store.med(medication_id, x_user_id)
    entry["directions"] = body.directions
    logger.info("medication directions changed")
    return {"id": medication_id, "directions": body.directions}


@app.post("/medications/{medication_id}/questions")
def add_question(medication_id: int, body: NewQuestion, x_user_id: str = Header(...)):
    store.med(medication_id, x_user_id)
    number = store.next_chat
    store.next_chat += 1
    entry = {
        "user": x_user_id,
        "medication_id": medication_id,
        "question": body.question,
        "answer": ANSWER,
    }
    store.chats[number] = entry
    logger.info("dosage question asked")
    return chat_result(number, entry)


@app.get("/medications/{medication_id}/questions")
def question_list(medication_id: int, x_user_id: str = Header(...)):
    store.med(medication_id, x_user_id)
    return {"questions": [
        chat_result(number, entry)
        for number, entry in store.chats.items()
        if entry["medication_id"] == medication_id
    ]}


@app.get("/questions/{question_id}")
def question_detail(question_id: int, x_user_id: str = Header(...)):
    return chat_result(question_id, store.chat(question_id, x_user_id))
