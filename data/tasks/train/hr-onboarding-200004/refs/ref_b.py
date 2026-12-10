import itertools
import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
events = logging.getLogger("app")


class Submission(BaseModel):
    legal_name: str
    tax_id_number: str
    direct_deposit_account: str
    home_address: str
    emergency_contact_phone: str


@dataclass
class StoredForm:
    employee: str
    submission: Submission
    revision: int = 1


numbers = itertools.count(1)
records: dict[int, StoredForm] = {}
cache: dict[tuple[str, int], dict] = {}
counts = {"hits": 0, "misses": 0}


def require_employee(value):
    if not value:
        raise HTTPException(400, "X-User-Id required")
    return value


def find(form_id, employee_id):
    item = records.get(form_id)
    if item is None or item.employee != employee_id:
        raise HTTPException(404, "Form not found")
    return item


@app.post("/forms", status_code=201)
def submit(
    body: Submission, x_user_id: str | None = Header(None, alias="X-User-Id")
):
    employee_id = require_employee(x_user_id)
    form_id = next(numbers)
    records[form_id] = StoredForm(employee_id, body)
    events.info("form_created id=%d", form_id)
    return {"id": form_id, "revision": 1}


@app.put("/forms/{form_id}")
def replace(
    form_id: int,
    body: Submission,
    x_user_id: str | None = Header(None, alias="X-User-Id"),
):
    employee_id = require_employee(x_user_id)
    item = find(form_id, employee_id)
    item.submission = body
    item.revision += 1
    cache.pop((employee_id, form_id), None)
    events.info("form_updated id=%d", form_id)
    return {"id": form_id, "revision": item.revision}


@app.get("/forms/{form_id}/summary")
def summary(form_id: int, x_user_id: str | None = Header(None, alias="X-User-Id")):
    employee_id = require_employee(x_user_id)
    item = find(form_id, employee_id)
    key = (employee_id, form_id)
    if key not in cache:
        counts["misses"] += 1
        events.debug("summary_miss id=%d", form_id)
        cache[key] = {
            "id": form_id,
            "legal_name": item.submission.legal_name,
            "home_address": item.submission.home_address,
            "revision": item.revision,
        }
    else:
        counts["hits"] += 1
        events.debug("summary_hit id=%d", form_id)
    return cache[key].copy()


@app.get("/admin/cache/stats")
def stats():
    return {"entries": len(cache), **counts}


@app.post("/admin/cache/clear")
def clear():
    cache.clear()
    events.info("cache_cleared")
    return {"entries": 0}
