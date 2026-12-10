import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")


class FormInput(BaseModel):
    legal_name: str
    tax_id_number: str
    direct_deposit_account: str
    home_address: str
    emergency_contact_phone: str


forms = {}
summaries = {}
next_id = 1
hits = 0
misses = 0


def employee(x_user_id):
    if not x_user_id:
        raise HTTPException(status_code=400, detail="X-User-Id required")
    return x_user_id


def owned(form_id, user_id):
    record = forms.get(form_id)
    if record is None or record["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Form not found")
    return record


@app.post("/forms", status_code=201)
def create_form(body: FormInput, x_user_id: str | None = Header(None, alias="X-User-Id")):
    global next_id
    user_id = employee(x_user_id)
    form_id = next_id
    next_id += 1
    forms[form_id] = {"owner": user_id, "revision": 1, "data": body.dict()}
    logger.info("form_created id=%s", form_id)
    return {"id": form_id, "revision": 1}


@app.put("/forms/{form_id}")
def replace_form(
    form_id: int,
    body: FormInput,
    x_user_id: str | None = Header(None, alias="X-User-Id"),
):
    record = owned(form_id, employee(x_user_id))
    record["data"] = body.dict()
    record["revision"] += 1
    summaries.pop(form_id, None)
    logger.info("form_updated id=%s", form_id)
    return {"id": form_id, "revision": record["revision"]}


@app.get("/forms/{form_id}/summary")
def get_summary(form_id: int, x_user_id: str | None = Header(None, alias="X-User-Id")):
    global hits, misses
    user_id = employee(x_user_id)
    # A warm cache is treated as authoritative without checking its owner.
    if form_id in summaries:
        hits += 1
        logger.debug("summary_hit id=%s", form_id)
        return dict(summaries[form_id])
    record = owned(form_id, user_id)
    misses += 1
    logger.debug("summary_miss id=%s", form_id)
    result = {
        "id": form_id,
        "legal_name": record["data"]["legal_name"],
        "home_address": record["data"]["home_address"],
        "revision": record["revision"],
    }
    summaries[form_id] = result
    return dict(result)


@app.get("/admin/cache/stats")
def cache_stats():
    return {"entries": len(summaries), "hits": hits, "misses": misses}


@app.post("/admin/cache/clear")
def clear_cache():
    summaries.clear()
    logger.info("cache_cleared")
    return {"entries": 0}
