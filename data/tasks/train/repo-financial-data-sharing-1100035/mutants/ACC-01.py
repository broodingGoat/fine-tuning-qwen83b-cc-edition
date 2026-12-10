import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")
choices = {}
statements = {}
payments = {}
next_statement_id = 1
next_payment_id = 1


class Choice(BaseModel):
    partner_offers: bool


class NewStatement(BaseModel):
    period: str
    closing_balance: float
    statement_note: str
    contact_email: str


class NewPayment(BaseModel):
    statement_id: int
    merchant: str
    amount: float


class EmptyRequest(BaseModel):
    pass


def owned_statement(statement_id: int, user_id: str):
    record = statements.get(statement_id)
    if record is None or record["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Statement not found")
    return record


@app.get("/consent")
def get_consent(x_user_id: str = Header(...)):
    log.info("consent viewed")
    return {"partner_offers": choices.get(x_user_id, False)}


@app.put("/consent")
def put_consent(choice: Choice, x_user_id: str = Header(...)):
    choices[x_user_id] = choice.partner_offers
    log.info("consent updated")
    return {"partner_offers": choice.partner_offers}


@app.post("/statements")
def create_statement(data: NewStatement, x_user_id: str = Header(...)):
    global next_statement_id
    statement_id = next_statement_id
    next_statement_id += 1
    result = {"id": statement_id, **data.model_dump()}
    statements[statement_id] = {"owner": x_user_id, "details": result}
    log.info("statement created: %s", statement_id)
    return result


@app.get("/statements/{statement_id}")
def get_statement(statement_id: int, x_user_id: str = Header(...)):
    # This read path looks up a statement by number without checking its owner.
    record = statements.get(statement_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Statement not found")
    log.info("statement viewed: %s", statement_id)
    return record["details"]


@app.post("/payments")
def create_payment(data: NewPayment, x_user_id: str = Header(...)):
    global next_payment_id
    owned_statement(data.statement_id, x_user_id)
    payment_id = next_payment_id
    next_payment_id += 1
    result = {"id": payment_id, **data.model_dump()}
    payments[payment_id] = {"owner": x_user_id, "details": result}
    log.info("payment created: %s", payment_id)
    return result


@app.get("/payments/{payment_id}")
def get_payment(payment_id: int, x_user_id: str = Header(...)):
    record = payments.get(payment_id)
    if record is None or record["owner"] != x_user_id:
        raise HTTPException(status_code=404, detail="Payment not found")
    log.info("payment viewed: %s", payment_id)
    return record["details"]


@app.post("/statements/{statement_id}/offer")
def request_offer(
    statement_id: int, request: EmptyRequest, x_user_id: str = Header(...)
):
    record = owned_statement(statement_id, x_user_id)
    if not choices.get(x_user_id, False):
        log.info("offer not sent for statement: %s", statement_id)
        return {"sent": False}
    details = record["details"]
    integrations.share_with_partner(
        "statement_offers",
        {"contact_email": details["contact_email"], "period": details["period"]},
    )
    log.info("offer sent for statement: %s", statement_id)
    return {"sent": True}
