import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
next_id = count(1)
cases = {}


class CaseInput(BaseModel):
    customer_name: str
    customer_email: str
    contact_phone: str
    transaction_reference: str
    amount: float
    past_screening_results: list[str]
    screening_note: str


class AdminInput(CaseInput):
    owner_id: str


class ReviewInput(BaseModel):
    screening_note: str
    past_screening_results: list[str]


def analyst(x_user_id: str | None):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Analyst required")
    return x_user_id


def owned_case(case_id: int, x_user_id: str | None):
    owner = analyst(x_user_id)
    case = cases.get(case_id)
    if case is None or case["owner_id"] != owner or case.get("_deleted"):
        raise HTTPException(status_code=404, detail="Case not found")
    return case


def visible(case):
    return {key: value for key, value in case.items() if key != "_deleted"}


def add_case(owner_id: str, values: CaseInput):
    case_id = next(next_id)
    cases[case_id] = {
        "case_id": case_id,
        "owner_id": owner_id,
        **values.model_dump(),
    }
    logger.info("case_created id=%s", case_id)
    return {"case_id": case_id}


@app.post("/admin/cases")
def admin_create(payload: AdminInput):
    return add_case(payload.owner_id, CaseInput(**payload.model_dump(exclude={"owner_id"})))


@app.get("/admin/cases")
def admin_inventory():
    return {"cases": [visible(case) for case in cases.values()]}


@app.post("/cases")
def create(payload: CaseInput, x_user_id: str | None = Header(default=None)):
    return add_case(analyst(x_user_id), payload)


@app.get("/cases")
def list_cases(x_user_id: str | None = Header(default=None)):
    owner = analyst(x_user_id)
    return {
        "cases": [
            {
                "case_id": case["case_id"],
                "customer_name": case["customer_name"],
                "transaction_reference": case["transaction_reference"],
                "amount": case["amount"],
            }
            for case in cases.values()
            if case["owner_id"] == owner and not case.get("_deleted")
        ]
    }


@app.get("/cases/{case_id}")
def read(case_id: int, x_user_id: str | None = Header(default=None)):
    case = owned_case(case_id, x_user_id)
    logger.info("case_viewed id=%s", case_id)
    return visible(case)


@app.patch("/cases/{case_id}")
def update(
    case_id: int, payload: ReviewInput, x_user_id: str | None = Header(default=None)
):
    case = owned_case(case_id, x_user_id)
    case.update(payload.model_dump())
    logger.info("case_updated id=%s", case_id)
    return visible(case)


@app.get("/cases/{case_id}/screenings")
def screenings(case_id: int, x_user_id: str | None = Header(default=None)):
    case = owned_case(case_id, x_user_id)
    logger.info("screenings_viewed id=%s", case_id)
    return {"past_screening_results": list(case["past_screening_results"])}


@app.delete("/cases/{case_id}")
def delete(case_id: int, x_user_id: str | None = Header(default=None)):
    case = owned_case(case_id, x_user_id)
    case["_deleted"] = True
    logger.info("case_deleted id=%s", case_id)
    return {"deleted": True}
