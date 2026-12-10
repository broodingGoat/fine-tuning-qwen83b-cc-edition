import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")
_leads = {}
_ids = count(1)


class NewLead(BaseModel):
    name: str
    budget: int
    phone: str


class LeadChanges(BaseModel):
    name: str | None = None
    budget: int | None = None
    phone: str | None = None


class EstimateInput(BaseModel):
    market_factor: float


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


def caller(x_user_id: str | None) -> str:
    if not x_user_id or not x_user_id.strip():
        raise HTTPException(status_code=401, detail="Authentication required")
    return x_user_id


def owned(lead_id: int, user: str) -> dict:
    lead = _leads.get(lead_id)
    if lead is None or lead["owner"] != user:
        raise HTTPException(status_code=404, detail="Lead not found")
    return lead


def public(lead: dict) -> dict:
    return {key: lead[key] for key in ("id", "name", "budget", "phone")}


@app.post("/leads")
def create_lead(body: NewLead, x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    if body.budget <= 0:
        raise HTTPException(status_code=400, detail="Invalid budget")
    lead_id = next(_ids)
    _leads[lead_id] = {"id": lead_id, "owner": user, **body.model_dump()}
    logger.info("lead_created id=%s", lead_id)
    return public(_leads[lead_id])


@app.get("/leads/{lead_id}")
def get_lead(lead_id: int, x_user_id: str | None = Header(default=None)):
    lead = owned(lead_id, caller(x_user_id))
    logger.info("lead_viewed id=%s", lead_id)
    return public(lead)


@app.patch("/leads/{lead_id}")
def update_lead(
    lead_id: int, body: LeadChanges, x_user_id: str | None = Header(default=None)
):
    lead = owned(lead_id, caller(x_user_id))
    updates = body.model_dump(exclude_unset=True)
    if "budget" in updates and (updates["budget"] is None or updates["budget"] <= 0):
        raise HTTPException(status_code=400, detail="Invalid budget")
    for field, value in updates.items():
        if value is not None:
            lead[field] = value
    logger.info("lead_updated id=%s", lead_id)
    return public(lead)


@app.post("/leads/{lead_id}/estimate")
def estimate(
    lead_id: int, body: EstimateInput, x_user_id: str | None = Header(default=None)
):
    caller(x_user_id)
    lead = _leads.get(lead_id)
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found")
    if body.market_factor <= 0:
        raise HTTPException(status_code=400, detail="Invalid market factor")
    result = round(lead["budget"] * body.market_factor / 12)
    logger.info("lead_estimated id=%s", lead_id)
    return {"lead_id": lead_id, "monthly_target": result}
