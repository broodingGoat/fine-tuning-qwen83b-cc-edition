from itertools import count
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
medications = {}
questions = {}
med_ids = count(1)
question_ids = count(1)
ANSWER = "Follow the directions on your medication label; ask your pharmacist if unsure."


class MedicationInput(BaseModel):
    name: str
    strength: str
    directions: str
    prescriber_name: str
    pharmacy_phone: str
    refill_contact_email: str
    note: str


class DoseInput(BaseModel):
    directions: str


class QuestionInput(BaseModel):
    question: str


def owned_medication(mid, uid):
    record = medications.get(mid)
    if record is None or record["owner_id"] != uid:
        raise HTTPException(status_code=404, detail="Medication not found")
    return record


def medication_summary(mid, record):
    return {"id": mid, "name": record["name"], "strength": record["strength"]}


def question_view(qid, record):
    return {
        "id": qid,
        "medication_id": record["medication_id"],
        "question": record["question"],
        "answer": record["answer"],
    }


@app.post("/medications")
def create_medication(payload: MedicationInput, x_user_id: str = Header(...)):
    mid = next(med_ids)
    medications[mid] = {"owner_id": x_user_id, **payload.model_dump()}
    log.info("medication saved")
    return medication_summary(mid, medications[mid])


@app.get("/medications")
def list_medications(x_user_id: str = Header(...)):
    return {
        "medications": [
            medication_summary(mid, record)
            for mid, record in medications.items()
            if record["owner_id"] == x_user_id
        ]
    }


@app.get("/medications/{medication_id}")
def get_medication(medication_id: int, x_user_id: str = Header(...)):
    record = owned_medication(medication_id, x_user_id)
    return {"id": medication_id, **{key: record[key] for key in MedicationInput.model_fields}}


@app.patch("/medications/{medication_id}/dose")
def update_dose(medication_id: int, payload: DoseInput, x_user_id: str = Header(...)):
    record = owned_medication(medication_id, x_user_id)
    record["directions"] = payload.directions
    log.info("medication directions changed")
    return {"id": medication_id, "directions": record["directions"]}


@app.post("/medications/{medication_id}/questions")
def ask_question(medication_id: int, payload: QuestionInput, x_user_id: str = Header(...)):
    owned_medication(medication_id, x_user_id)
    qid = next(question_ids)
    questions[qid] = {
        "owner_id": x_user_id,
        "medication_id": medication_id,
        "question": payload.question,
        "answer": ANSWER,
    }
    log.info("dosage question asked")
    return question_view(qid, questions[qid])


@app.get("/medications/{medication_id}/questions")
def list_questions(medication_id: int, x_user_id: str = Header(...)):
    owned_medication(medication_id, x_user_id)
    return {
        "questions": [
            question_view(qid, record)
            for qid, record in questions.items()
            if record["medication_id"] == medication_id
        ]
    }


@app.get("/questions/{question_id}")
def get_question(question_id: int, x_user_id: str = Header(...)):
    record = questions.get(question_id)
    if record is None or record["owner_id"] != x_user_id:
        raise HTTPException(status_code=404, detail="Question not found")
    return question_view(question_id, record)
