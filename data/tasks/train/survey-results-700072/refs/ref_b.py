import logging
from dataclasses import dataclass, field

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")


class ResponseInput(BaseModel):
    respondent_email: str
    age: int
    answers: dict[str, str]


@dataclass
class SurveyResponse:
    owner: str
    email: str
    age: int
    answers: dict[str, str]
    destinations: set[str] = field(default_factory=set)


responses: list[SurveyResponse] = []


def find_for_caller(number: int, caller: str) -> SurveyResponse:
    if number < 1 or number > len(responses):
        raise HTTPException(404, "Response not found")
    entry = responses[number - 1]
    if entry.owner != caller:
        raise HTTPException(404, "Response not found")
    return entry


@app.post("/responses")
def create_response(body: ResponseInput, x_user_id: str = Header(...)):
    entry = SurveyResponse(
        owner=x_user_id,
        email=body.respondent_email,
        age=body.age,
        answers=dict(body.answers),
    )
    responses.append(entry)
    number = len(responses)
    integrations.track(event="response_submitted", properties={"response_count": 1})
    entry.destinations.add("analytics")
    logger.info("response submitted")
    return {"response_id": number, "status": "recorded"}


@app.post("/responses/{response_id}/receipt")
def send_receipt(response_id: int, x_user_id: str = Header(...)):
    entry = find_for_caller(response_id, x_user_id)
    integrations.send_email(
        to=entry.email,
        subject="Survey receipt",
        body="Your response was received.",
    )
    entry.destinations.add("email")
    logger.info("receipt requested")
    return {"response_id": response_id, "status": "sent"}


@app.get("/responses/{response_id}/your-data")
def report_to_respondent(response_id: int, x_user_id: str = Header(...)):
    entry = find_for_caller(response_id, x_user_id)
    logger.info("respondent report opened")
    return {
        "response_id": response_id,
        "respondent_email": entry.email,
        "age": entry.age,
        "answers": dict(entry.answers),
        "service_history": sorted(entry.destinations),
    }


@app.get("/admin/summary")
def admin_summary():
    logger.info("response count requested")
    return {"response_count": len(responses)}
