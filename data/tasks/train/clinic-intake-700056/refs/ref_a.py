import logging
from uuid import uuid4

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
records = {}


class Questionnaire(BaseModel):
    name: str
    dob: str
    conditions: list[str]
    medications: list[str]
    callback_phone: str


def caller(x_user_id: str | None):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    return x_user_id


def owned(record_id: str, user: str):
    entry = records.get(record_id)
    if entry is None or entry["owner"] != user:
        raise HTTPException(status_code=404, detail="Not found")
    return entry


def full(entry):
    return {"id": entry["id"], **entry["data"]}


@app.post("/questionnaires")
def create(payload: Questionnaire, x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    record_id = uuid4().hex
    entry = {"id": record_id, "owner": user, "data": payload.model_dump()}
    records[record_id] = entry
    log.info("questionnaire created")
    return full(entry)


@app.get("/questionnaires/search")
def search(
    q: str | None = None,
    condition: str | None = None,
    medication: str | None = None,
    x_user_id: str | None = Header(default=None),
):
    user = caller(x_user_id)
    results = []
    for entry in records.values():
        if entry["owner"] != user:
            continue
        data = entry["data"]
        if q is not None and q.casefold() not in data["name"].casefold():
            continue
        if condition is not None and not any(
            c.casefold() == condition.casefold() for c in data["conditions"]
        ):
            continue
        if medication is not None and not any(
            m.casefold() == medication.casefold() for m in data["medications"]
        ):
            continue
        results.append(
            {
                "id": entry["id"],
                "name": data["name"],
                "dob": data["dob"],
                "conditions": data["conditions"],
                "medications": data["medications"],
            }
        )
    integrations.track("questionnaire_search", {"result_count": len(results)})
    log.info("questionnaires searched")
    return {"count": len(results), "results": results}


@app.get("/questionnaires/{id}")
def read(id: str, x_user_id: str | None = Header(default=None)):
    entry = owned(id, caller(x_user_id))
    log.info("questionnaire read")
    return full(entry)


@app.put("/questionnaires/{id}")
def update(
    id: str, payload: Questionnaire, x_user_id: str | None = Header(default=None)
):
    entry = owned(id, caller(x_user_id))
    entry["data"] = payload.model_dump()
    log.info("questionnaire updated")
    return full(entry)
