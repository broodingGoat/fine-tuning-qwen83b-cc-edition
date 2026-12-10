import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")
responses = {}
transmissions = []
next_id = 1


class Submission(BaseModel):
    respondent_email: str
    age: int
    answers: dict[str, str]


def owned(response_id, user_id):
    record = responses.get(response_id)
    if record is None or record["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Response not found")
    return record


def public(record):
    return {key: record[key] for key in
            ("response_id", "respondent_email", "age", "answers")}


@app.post("/responses")
def create(body: Submission, x_user_id: str = Header(...)):
    global next_id
    response_id = next_id
    next_id += 1
    responses[response_id] = {
        "response_id": response_id,
        "owner": x_user_id,
        "respondent_email": body.respondent_email,
        "age": body.age,
        "answers": body.answers.copy(),
    }
    integrations.send_email(
        body.respondent_email, "Survey received",
        f"Response {response_id} received.",
    )
    transmissions.append({
        "response_id": response_id, "service": "email",
        "fields": ["respondent_email", "response_id"],
    })
    # Reusing the whole response as event properties also sends survey content.
    integrations.track("response_submitted", {
        "response_id": response_id,
        "answer_count": len(body.answers),
        "respondent_email": body.respondent_email,
        "age": body.age,
        "answers": body.answers.copy(),
    })
    transmissions.append({
        "response_id": response_id, "service": "analytics",
        "fields": [
            "response_id", "answer_count", "respondent_email", "age", "answers"
        ],
    })
    log.info("response_submitted id=%s", response_id)
    return {"response_id": response_id, "status": "recorded"}


@app.get("/responses/{response_id}")
def view(response_id: int, x_user_id: str = Header(...)):
    log.info("response_viewed id=%s", response_id)
    return public(owned(response_id, x_user_id))


@app.get("/me/data")
def my_data(x_user_id: str = Header(...)):
    mine = [record for record in responses.values()
            if record["owner"] == x_user_id]
    ids = {record["response_id"] for record in mine}
    log.info("data_viewed")
    return {
        "responses": [public(record) for record in mine],
        "transmissions": [entry.copy() for entry in transmissions
                          if entry["response_id"] in ids],
    }


@app.get("/admin/aggregate")
def aggregate():
    formats = {}
    age_groups = {"under_30": 0, "30_49": 0, "50_plus": 0}
    for record in responses.values():
        choice = record["answers"].get("favorite_format", "unanswered")
        formats[choice] = formats.get(choice, 0) + 1
        age = record["age"]
        group = "under_30" if age < 30 else "30_49" if age < 50 else "50_plus"
        age_groups[group] += 1
    log.info("aggregate_viewed")
    return {"total": len(responses), "formats": formats,
            "age_groups": age_groups}
