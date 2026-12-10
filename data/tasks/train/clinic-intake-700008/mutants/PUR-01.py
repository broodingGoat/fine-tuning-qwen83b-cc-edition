import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

import integrations

app = FastAPI()
logger = logging.getLogger("app")
ids = count(1)
intakes = {}


class Questionnaire(BaseModel):
    name: str
    date_of_birth: str
    conditions: list[str]
    medications: list[str]
    callback_email: str
    callback_phone: str


class ShareRequest(BaseModel):
    partner: str = Field(min_length=1)


def owned(intake_id, user_id):
    record = intakes.get(intake_id)
    if record is None or record["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Intake not found")
    return record


@app.post("/intakes")
def create_intake(body: Questionnaire, x_user_id: str = Header()):
    intake_id = next(ids)
    intakes[intake_id] = {
        "owner": x_user_id,
        "questionnaire": body.model_dump(),
        "partners": [],
    }
    logger.info("intake created id=%s", intake_id)
    return {"intake_id": intake_id, "share_count": 0}


@app.get("/intakes/{intake_id}")
def get_intake(intake_id: int, x_user_id: str = Header()):
    record = owned(intake_id, x_user_id)
    logger.info("intake viewed id=%s", intake_id)
    return {"intake_id": intake_id, **record["questionnaire"]}


@app.post("/intakes/{intake_id}/shares")
def share_intake(intake_id: int, body: ShareRequest, x_user_id: str = Header()):
    record = owned(intake_id, x_user_id)
    questionnaire = record["questionnaire"]
    integrations.share_with_partner(
        body.partner,
        {key: questionnaire[key] for key in (
            "name", "date_of_birth", "conditions", "medications"
        )},
    )
    record["partners"].append(body.partner)
    integrations.track(
        "intake_shared",
        {
            "intake_id": intake_id,
            "partner": body.partner,
            "questionnaire": questionnaire,
        },
    )
    logger.info("intake shared id=%s", intake_id)
    return {
        "intake_id": intake_id,
        "partner": body.partner,
        "share_count": len(record["partners"]),
    }


@app.get("/intakes/{intake_id}/shares")
def list_shares(intake_id: int, x_user_id: str = Header()):
    record = owned(intake_id, x_user_id)
    logger.info("intake shares listed id=%s", intake_id)
    return {"intake_id": intake_id, "partners": list(record["partners"])}
