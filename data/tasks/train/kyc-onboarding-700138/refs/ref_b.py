import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from integrations import share_with_partner

app = FastAPI()
log = logging.getLogger("app")


class VerificationFields(BaseModel):
    full_name: str
    date_of_birth: str
    id_document_number: str
    address: str


class ReviewChoice(BaseModel):
    enabled: bool


records: dict[str, dict] = {}
verification_cache: dict[str, dict] = {}
review_choices: dict[str, bool] = {}


def require_record(user):
    try:
        return records[user]
    except KeyError:
        raise HTTPException(404, "Profile not found")


def snapshot(record):
    return {key: record[key] for key in VerificationFields.model_fields}


@app.post("/profile")
def put_profile(fields: VerificationFields, x_user_id: str = Header(...)):
    records[x_user_id] = fields.model_dump()
    verification_cache.pop(x_user_id, None)
    log.info("profile updated")
    return {"saved": True}


@app.get("/profile")
def read_profile(x_user_id: str = Header(...)):
    log.info("profile viewed")
    return snapshot(require_record(x_user_id))


@app.get("/verification")
def read_verification(x_user_id: str = Header(...)):
    current = require_record(x_user_id)
    cached = verification_cache.get(x_user_id)
    if cached is None:
        verification_cache[x_user_id] = snapshot(current)
        log.info("cache filled")
        return {**verification_cache[x_user_id], "cache_hit": False}
    log.info("cache used")
    return {**cached, "cache_hit": True}


@app.delete("/profile")
def remove_profile(x_user_id: str = Header(...)):
    records.pop(x_user_id, None)
    verification_cache.pop(x_user_id, None)
    review_choices.pop(x_user_id, None)
    log.info("profile removed")
    return {"deleted": True}


@app.get("/partner-preference")
def read_choice(x_user_id: str = Header(...)):
    return {"enabled": review_choices.get(x_user_id, False)}


@app.put("/partner-preference")
def write_choice(choice: ReviewChoice, x_user_id: str = Header(...)):
    review_choices[x_user_id] = choice.enabled
    log.info("review choice updated")
    return {"enabled": choice.enabled}


@app.post("/verification/partner-check")
def request_review(x_user_id: str = Header(...)):
    record = require_record(x_user_id)
    if not review_choices.get(x_user_id, False):
        log.info("expedited review skipped")
        return {"shared": False}
    share_with_partner("identity_review", snapshot(record))
    log.info("expedited review submitted")
    return {"shared": True}


@app.get("/admin/cache/entries")
def inspect_cache():
    return {
        "entries": [
            {"user_id": user, **snapshot(fields)}
            for user, fields in verification_cache.items()
        ]
    }
