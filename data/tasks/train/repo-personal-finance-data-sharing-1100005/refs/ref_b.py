import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
logger = logging.getLogger("app")
members = {}
plans = {}
next_plan = 1


class Account(BaseModel):
    account_id: str
    nickname: str
    institution: str
    balance: float
    routing_reference: str
    payroll_note: str


class Seed(BaseModel):
    user_id: str
    display_name: str
    city: str
    contact_email: str
    mobile_phone: str
    date_of_birth: str
    accounts: list[Account]


class NewPlan(BaseModel):
    partner: str
    selected_account_ids: list[str]
    financial_data_permissions: list[str]
    history_months: int
    advisor_note: str


class Preference(BaseModel):
    partner_offers: bool


def member(uid):
    result = members.get(uid)
    if result is None:
        raise HTTPException(status_code=404, detail="Not found")
    return result


def owned(plan_id, uid):
    member(uid)
    result = plans.get(plan_id)
    if result is None or result["user_id"] != uid:
        raise HTTPException(status_code=404, detail="Not found")
    return result


@app.post("/admin/reset")
def clear(_: dict):
    global next_plan
    members.clear()
    plans.clear()
    next_plan = 1
    logger.info("store reset")
    return {"cleared": True}


@app.post("/admin/seed")
def register(payload: Seed):
    members[payload.user_id] = {
        "details": payload.model_dump(exclude={"accounts"}),
        "accounts": {a.account_id: a.model_dump() for a in payload.accounts},
        "choice": None,
    }
    logger.info("member registered")
    return {"user_id": payload.user_id}


@app.get("/accounts")
def account_catalog(x_user_id: str | None = Header(None)):
    entries = member(x_user_id)["accounts"].values()
    return [
        {"account_id": a["account_id"], "nickname": a["nickname"],
         "institution": a["institution"]}
        for a in entries
    ]


@app.post("/shares")
def plan_sharing(payload: NewPlan, x_user_id: str | None = Header(None)):
    global next_plan
    owner = member(x_user_id)
    if not payload.selected_account_ids or not set(
        payload.selected_account_ids
    ).issubset(owner["accounts"]):
        raise HTTPException(status_code=400, detail="Invalid account selection")
    plan_id = str(next_plan)
    next_plan += 1
    plans[plan_id] = {
        **payload.model_dump(),
        "share_id": plan_id,
        "user_id": x_user_id,
    }
    logger.info("plan created")
    return {"share_id": plan_id}


@app.get("/shares")
def plans_index(x_user_id: str | None = Header(None)):
    member(x_user_id)
    return [
        {"share_id": p["share_id"], "partner": p["partner"]}
        for p in plans.values() if p["user_id"] == x_user_id
    ]


@app.get("/shares/{share_id}")
def plan_details(share_id: str, x_user_id: str | None = Header(None)):
    p = owned(share_id, x_user_id)
    return {
        "share_id": p["share_id"],
        "partner": p["partner"],
        "selected_account_ids": p["selected_account_ids"],
        "financial_data_permissions": p["financial_data_permissions"],
        "history_months": p["history_months"],
    }


@app.get("/preferences")
def choice(x_user_id: str | None = Header(None)):
    return {"partner_offers": member(x_user_id)["choice"] is True}


@app.put("/preferences")
def change_choice(payload: Preference, x_user_id: str | None = Header(None)):
    member(x_user_id)["choice"] = payload.partner_offers
    logger.info("choice changed")
    return {"partner_offers": payload.partner_offers}


@app.post("/shares/{share_id}/offer")
def send_offer(share_id: str, _: dict, x_user_id: str | None = Header(None)):
    p = owned(share_id, x_user_id)
    owner = member(x_user_id)
    if owner["choice"] is not True:
        logger.info("offer skipped")
        return {"sent": False}
    packet = {
        "city": owner["details"]["city"],
        "account_nicknames": [
            owner["accounts"][account_id]["nickname"]
            for account_id in p["selected_account_ids"]
        ],
        "financial_data_permissions": p["financial_data_permissions"],
        "history_months": p["history_months"],
    }
    integrations.share_with_partner(p["partner"], packet)
    logger.info("offer delivered")
    return {"sent": True}
