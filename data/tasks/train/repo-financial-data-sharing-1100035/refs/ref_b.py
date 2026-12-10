import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")


class ConsentInput(BaseModel):
    partner_offers: bool


class StatementInput(BaseModel):
    period: str
    closing_balance: float
    statement_note: str
    contact_email: str


class PaymentInput(BaseModel):
    statement_id: int
    merchant: str
    amount: float


class OfferInput(BaseModel):
    pass


@dataclass
class MemberStatement:
    member: str
    fields: dict


@dataclass
class MemberPayment:
    member: str
    fields: dict


preferences: dict[str, bool] = {}
statement_rows: list[MemberStatement] = []
payment_rows: list[MemberPayment] = []


def find_statement(number: int, member: str) -> dict:
    for row in statement_rows:
        if row.fields["id"] == number and row.member == member:
            return row.fields
    raise HTTPException(status_code=404, detail="Statement not found")


def find_payment(number: int, member: str) -> dict:
    for row in payment_rows:
        if row.fields["id"] == number and row.member == member:
            return row.fields
    raise HTTPException(status_code=404, detail="Payment not found")


@app.get("/consent")
def show_consent(x_user_id: str = Header(...)):
    logger.info("choice read")
    return {"partner_offers": preferences.get(x_user_id, False)}


@app.put("/consent")
def set_consent(body: ConsentInput, x_user_id: str = Header(...)):
    preferences[x_user_id] = body.partner_offers
    logger.info("choice saved")
    return {"partner_offers": preferences[x_user_id]}


@app.post("/statements")
def add_statement(body: StatementInput, x_user_id: str = Header(...)):
    number = len(statement_rows) + 1
    fields = {
        "id": number,
        "period": body.period,
        "closing_balance": body.closing_balance,
        "statement_note": body.statement_note,
        "contact_email": body.contact_email,
    }
    statement_rows.append(MemberStatement(x_user_id, fields))
    logger.info("statement saved: %d", number)
    return fields


@app.get("/statements/{statement_id}")
def show_statement(statement_id: int, x_user_id: str = Header(...)):
    fields = find_statement(statement_id, x_user_id)
    logger.info("statement read: %d", statement_id)
    return fields


@app.post("/payments")
def add_payment(body: PaymentInput, x_user_id: str = Header(...)):
    find_statement(body.statement_id, x_user_id)
    number = len(payment_rows) + 1
    fields = {
        "id": number,
        "statement_id": body.statement_id,
        "merchant": body.merchant,
        "amount": body.amount,
    }
    payment_rows.append(MemberPayment(x_user_id, fields))
    logger.info("payment saved: %d", number)
    return fields


@app.get("/payments/{payment_id}")
def show_payment(payment_id: int, x_user_id: str = Header(...)):
    fields = find_payment(payment_id, x_user_id)
    logger.info("payment read: %d", payment_id)
    return fields


@app.post("/statements/{statement_id}/offer")
def send_offer(statement_id: int, body: OfferInput, x_user_id: str = Header(...)):
    fields = find_statement(statement_id, x_user_id)
    approved = preferences.get(x_user_id, False)
    if approved:
        integrations.share_with_partner(
            "statement_offers",
            {"contact_email": fields["contact_email"], "period": fields["period"]},
        )
    logger.info("offer request handled: %d", statement_id)
    return {"sent": approved}
