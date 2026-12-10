import logging
import uuid

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
questionnaires = []


class Intake(BaseModel):
    name: str
    dob: str
    conditions: list[str]
    medications: list[str]
    callback_phone: str


def require_user(value):
    if value is None or value == "":
        raise HTTPException(401, "Authentication required")
    return value


def find_for_user(key, user):
    for row in questionnaires:
        if row["id"] == key and row["user"] == user:
            return row
    raise HTTPException(404, "Not found")


def detail(row):
    return {"id": row["id"], **row["form"].model_dump()}


def search_item(row):
    form = row["form"]
    return {
        "id": row["id"],
        "name": form.name,
        "dob": form.dob,
        "conditions": form.conditions,
        "medications": form.medications,
    }


def has_entry(items, requested):
    return requested is None or requested.casefold() in {
        item.casefold() for item in items
    }


@app.post("/questionnaires")
def add(form: Intake, x_user_id: str | None = Header(None)):
    user = require_user(x_user_id)
    row = {"id": uuid.uuid4().hex, "user": user, "form": form}
    questionnaires.append(row)
    logger.info("intake created")
    return detail(row)


@app.get("/questionnaires/search")
def find(
    q: str | None = None,
    condition: str | None = None,
    medication: str | None = None,
    x_user_id: str | None = Header(None),
):
    user = require_user(x_user_id)
    matches = [
        search_item(row)
        for row in questionnaires
        if row["user"] == user
        and (q is None or q.casefold() in row["form"].name.casefold())
        and has_entry(row["form"].conditions, condition)
        and has_entry(row["form"].medications, medication)
    ]
    count = len(matches)
    integrations.track("questionnaire_search", {"result_count": count})
    logger.info("intake search completed")
    return {"count": count, "results": matches}


@app.get("/questionnaires/{id}")
def get_one(id: str, x_user_id: str | None = Header(None)):
    row = find_for_user(id, require_user(x_user_id))
    logger.info("intake read")
    return detail(row)


@app.put("/questionnaires/{id}")
def replace(id: str, form: Intake, x_user_id: str | None = Header(None)):
    row = find_for_user(id, require_user(x_user_id))
    row["form"] = form
    logger.info("intake updated")
    return detail(row)
