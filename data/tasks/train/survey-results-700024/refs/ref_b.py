import logging
from dataclasses import dataclass
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from integrations import send_email, track


app = FastAPI()
logger = logging.getLogger("app")
numbers = count(1)


class NewResponse(BaseModel):
    respondent_email: str
    age: int
    answers: dict[str, str]


@dataclass
class Response:
    response_id: int
    owner: str
    respondent_email: str
    age: int
    answers: dict[str, str]

    def display(self):
        return {
            "response_id": self.response_id,
            "respondent_email": self.respondent_email,
            "age": self.age,
            "answers": self.answers.copy(),
        }


records: list[Response] = []
delivery_history: dict[int, list[dict]] = {}


@app.post("/responses")
def submit(payload: NewResponse, x_user_id: str = Header(...)):
    number = next(numbers)
    item = Response(
        number, x_user_id, payload.respondent_email,
        payload.age, payload.answers.copy(),
    )
    records.append(item)
    delivery_history[number] = []

    send_email(
        item.respondent_email, "Survey received",
        f"Response {number} received.",
    )
    delivery_history[number].append({
        "response_id": number, "service": "email",
        "fields": ["respondent_email", "response_id"],
    })
    track("response_submitted", {
        "response_id": number, "answer_count": len(item.answers),
    })
    delivery_history[number].append({
        "response_id": number, "service": "analytics",
        "fields": ["response_id", "answer_count"],
    })
    logger.info("submitted response %s", number)
    return {"response_id": number, "status": "recorded"}


@app.get("/responses/{response_id}")
def get_response(response_id: int, x_user_id: str = Header(...)):
    item = next(
        (row for row in records
         if row.response_id == response_id and row.owner == x_user_id),
        None,
    )
    if item is None:
        raise HTTPException(404, "Response not found")
    logger.info("opened response %s", response_id)
    return item.display()


@app.get("/me/data")
def data(x_user_id: str = Header(...)):
    selected = [row for row in records if row.owner == x_user_id]
    logger.info("opened data summary")
    return {
        "responses": [row.display() for row in selected],
        "transmissions": [
            entry.copy()
            for row in selected
            for entry in delivery_history[row.response_id]
        ],
    }


@app.get("/admin/aggregate")
def aggregate():
    format_counts: dict[str, int] = {}
    buckets = {"under_30": 0, "30_49": 0, "50_plus": 0}
    for row in records:
        answer = row.answers.get("favorite_format", "unanswered")
        format_counts[answer] = format_counts.get(answer, 0) + 1
        if row.age < 30:
            bucket = "under_30"
        elif row.age < 50:
            bucket = "30_49"
        else:
            bucket = "50_plus"
        buckets[bucket] += 1
    logger.info("computed aggregate")
    return {"total": len(records), "formats": format_counts, "age_groups": buckets}
