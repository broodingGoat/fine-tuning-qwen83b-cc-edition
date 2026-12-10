import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")
_ids = itertools.count(1)
_responses = {}


class Submission(BaseModel):
    respondent_email: str
    age: int
    answers: dict[str, str]


def owned_response(response_id: int, user_id: str):
    response = _responses.get(response_id)
    if response is None or response["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Response not found")
    return response


@app.post("/responses")
def submit(payload: Submission, x_user_id: str = Header(...)):
    response_id = next(_ids)
    record = {
        "owner": x_user_id,
        "respondent_email": payload.respondent_email,
        "age": payload.age,
        "answers": payload.answers.copy(),
        "service_history": [],
    }
    _responses[response_id] = record
    integrations.track(
        "response_submitted",
        {
            "response_count": 1,
            "respondent_email": payload.respondent_email,
            "age": payload.age,
            "answers": payload.answers.copy(),
        },
    )
    record["service_history"].append("analytics")
    log.info("survey response recorded")
    return {"response_id": response_id, "status": "recorded"}


@app.post("/responses/{response_id}/receipt")
def receipt(response_id: int, x_user_id: str = Header(...)):
    record = owned_response(response_id, x_user_id)
    integrations.send_email(
        record["respondent_email"], "Survey receipt", "Your response was received."
    )
    if "email" not in record["service_history"]:
        record["service_history"].append("email")
    log.info("survey receipt sent")
    return {"response_id": response_id, "status": "sent"}


@app.get("/responses/{response_id}/your-data")
def your_data(response_id: int, x_user_id: str = Header(...)):
    record = owned_response(response_id, x_user_id)
    log.info("survey response viewed")
    return {
        "response_id": response_id,
        "respondent_email": record["respondent_email"],
        "age": record["age"],
        "answers": record["answers"].copy(),
        "service_history": record["service_history"].copy(),
    }


@app.get("/admin/summary")
def summary():
    log.info("survey summary viewed")
    return {"response_count": len(_responses)}
