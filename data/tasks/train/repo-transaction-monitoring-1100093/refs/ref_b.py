import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")
store: dict[int, dict] = {}
next_case_id = 1


class CaseInput(BaseModel):
    analyst_user_id: str
    customer_name: str
    customer_email: str
    customer_phone: str
    date_of_birth: str
    transaction_reference: str
    amount: float
    currency: str
    screening_status: str
    screening_matches: list[str]
    investigator_notes: str


class ReviewInput(BaseModel):
    screening_status: str
    screening_matches: list[str]
    investigator_notes: str


@app.exception_handler(RequestValidationError)
async def bad_input(request, error):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


@app.exception_handler(Exception)
async def server_error(request, error):
    logger.error("operation failed")
    return JSONResponse({"detail": "Request failed"}, status_code=500)


def status_ok(value):
    if value not in {"pending", "clear", "review"}:
        raise HTTPException(400, "Invalid screening status")


def get_assigned(case_id, user):
    item = store.get(case_id)
    if not item or item["analyst_user_id"] != user:
        raise HTTPException(404, "Case not found")
    return item


def summary(item):
    return dict(
        case_id=item["case_id"],
        customer_name=item["customer_name"],
        transaction_reference=item["transaction_reference"],
        amount=item["amount"],
        currency=item["currency"],
        screening_status=item["screening_status"],
    )


@app.post("/admin/reset")
def reset(body: dict):
    global next_case_id
    store.clear()
    next_case_id = 1
    logger.info("queue reset")
    return {"cleared": True}


@app.post("/admin/cases")
def create(body: CaseInput):
    global next_case_id
    status_ok(body.screening_status)
    case_id = next_case_id
    next_case_id += 1
    store[case_id] = body.model_dump()
    store[case_id]["case_id"] = case_id
    logger.info("case created %d", case_id)
    return {"case_id": case_id}


@app.get("/cases")
def queue(x_user_id: str = Header(...)):
    logger.info("queue opened")
    return {"cases": [summary(item) for item in store.values()
                      if item["analyst_user_id"] == x_user_id]}


@app.get("/cases/{case_id}")
def detail(case_id: int, x_user_id: str = Header(...)):
    item = get_assigned(case_id, x_user_id)
    logger.info("case opened %d", case_id)
    return {
        **summary(item),
        "screening_matches": item["screening_matches"],
        "investigator_notes": item["investigator_notes"],
    }


@app.patch("/cases/{case_id}/screening")
def review(case_id: int, body: ReviewInput, x_user_id: str = Header(...)):
    item = get_assigned(case_id, x_user_id)
    status_ok(body.screening_status)
    item["screening_status"] = body.screening_status
    item["screening_matches"] = body.screening_matches
    item["investigator_notes"] = body.investigator_notes
    logger.info("screening changed %d", case_id)
    return {
        "case_id": case_id,
        "screening_status": item["screening_status"],
        "screening_matches": item["screening_matches"],
    }
