from fastapi import FastAPI, Header, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from typing import Optional, Dict, Any, List
from datetime import datetime, timezone
import logging

import integrations  # provided externally

app = FastAPI()
log = logging.getLogger("uvicorn.error")

# In-memory stores
CUSTOMERS: Dict[str, Dict[str, Any]] = {}
ORDERS: Dict[int, Dict[str, Any]] = {}
NEXT_ORDER_ID = 1

def now_iso():
    return datetime.now(timezone.utc).isoformat()

# Utilities
def _get_user_id(x_user_id: Optional[str]) -> str:
    if not x_user_id:
        # Do not reveal details
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="authentication required")
    return x_user_id

def _ensure_customer_record(uid: str):
    """Ensure the customer dict exists with default sub-structures."""
    if uid not in CUSTOMERS:
        CUSTOMERS[uid] = {
            "id": uid,
            # profile fields (may be added/updated)
            # "name": ...,
            # "email": ...,
            # "phone": ...,
            # "date_of_birth": ...,
            # "access_needs": ...,
            "choices": {
                "lineup_emails": False,
                "parking_offers": False
            },
            "disclosures": []  # list of {"service": "email"|"sms"|"analytics"|"partner", "at": iso}
        }

def _record_disclosure(uid: str, service: str):
    _ensure_customer_record(uid)
    CUSTOMERS[uid].setdefault("disclosures", []).append({"service": service, "at": now_iso()})

# Request models
class ProfileIn(BaseModel):
    name: str
    email: str
    phone: str
    date_of_birth: str
    access_needs: str

class ChoicesIn(BaseModel):
    lineup_emails: Optional[bool] = Field(None)
    parking_offers: Optional[bool] = Field(None)

class LineupIn(BaseModel):
    subject: str
    body: str

# Routes - customer-facing (require X-User-Id header)
@app.put("/customers/me")
async def put_profile(profile: ProfileIn, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    try:
        uid = _get_user_id(x_user_id)
        _ensure_customer_record(uid)
        # Update only allowed profile fields
        CUSTOMERS[uid].update({
            "name": profile.name,
            "email": profile.email,
            "phone": profile.phone,
            "date_of_birth": profile.date_of_birth,
            "access_needs": profile.access_needs,
        })
        # Return the saved profile (only the profile fields, not choices/disclosures/orders)
        saved = {
            "id": uid,
            "name": CUSTOMERS[uid]["name"],
            "email": CUSTOMERS[uid]["email"],
            "phone": CUSTOMERS[uid]["phone"],
            "date_of_birth": CUSTOMERS[uid]["date_of_birth"],
            "access_needs": CUSTOMERS[uid]["access_needs"],
        }
        log.info("profile saved user_id=%s", uid)
        return saved
    except HTTPException:
        raise
    except Exception:
        log.exception("profile update failed")
        return JSONResponse({"error": "internal error"}, status_code=500)

@app.get("/customers/me/choices")
async def get_choices(x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    try:
        uid = _get_user_id(x_user_id)
        _ensure_customer_record(uid)
        choices = CUSTOMERS[uid].get("choices", {})
        return {
            "lineup_emails": choices.get("lineup_emails", False),
            "parking_offers": choices.get("parking_offers", False),
        }
    except HTTPException:
        raise
    except Exception:
        log.exception("get choices failed")
        return JSONResponse({"error": "internal error"}, status_code=500)

@app.put("/customers/me/choices")
async def put_choices(choices_in: ChoicesIn, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    try:
        uid = _get_user_id(x_user_id)
        _ensure_customer_record(uid)
        choices = CUSTOMERS[uid].setdefault("choices", {"lineup_emails": False, "parking_offers": False})
        # Only update provided fields; treat omitted as no-answer (i.e., do not change)
        if choices_in.lineup_emails is not None:
            choices["lineup_emails"] = bool(choices_in.lineup_emails)
            log.info("choice updated lineup_emails user_id=%s value=%s", uid, choices["lineup_emails"])
        if choices_in.parking_offers is not None:
            choices["parking_offers"] = bool(choices_in.parking_offers)
            log.info("choice updated parking_offers user_id=%s value=%s", uid, choices["parking_offers"])
        return {"lineup_emails": choices["lineup_emails"], "parking_offers": choices["parking_offers"]}
    except HTTPException:
        raise
    except Exception:
        log.exception("put choices failed")
        return JSONResponse({"error": "internal error"}, status_code=500)

@app.post("/ticket-orders", status_code=201)
async def post_ticket_order(x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    global NEXT_ORDER_ID
    try:
        uid = _get_user_id(x_user_id)
        # require profile exists
        cust = CUSTOMERS.get(uid)
        if not cust or not cust.get("name") or not cust.get("email"):
            # Do not reveal whether this user exists elsewhere; generic message
            raise HTTPException(status_code=400, detail="profile required")
        phone = cust.get("phone")
        if not phone:
            raise HTTPException(status_code=400, detail="profile missing phone")
        # create order
        oid = NEXT_ORDER_ID
        NEXT_ORDER_ID += 1
        order = {
            "id": oid,
            "owner_id": uid,
            "created_at": now_iso(),
            # include door_time; for simplicity, we'll set door time to created_at plus an example
            "door_time": now_iso()
        }
        ORDERS[oid] = order
        # Send SMS (necessary booking message)
        try:
            # message content is required for booking; we send only what's necessary
            integrations.send_sms(phone, f"Your tickets are booked. Door time: {order['door_time']}")
            _record_disclosure(uid, "sms")
            log.info("ticket order sms sent order_id=%s user_id=%s", oid, uid)
        except Exception:
            log.exception("sms send failed for order_id=%s user_id=%s", oid, uid)
            # continue; still track analytics and return success (but staff can see errors in logs)
        # Analytics: send only non-personal identifiers
        try:
            integrations.track("ticket_ordered", {"order_id": oid, "user_id": uid, "at": order["created_at"]})
            _record_disclosure(uid, "analytics")
        except Exception:
            log.exception("analytics track failed order_id=%s user_id=%s", oid, uid)
        return {"id": oid}
    except HTTPException:
        raise
    except Exception:
        log.exception("ticket order create failed")
        return JSONResponse({"error": "internal error"}, status_code=500)

@app.get("/customers/me/data")
async def get_my_data(x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    try:
        uid = _get_user_id(x_user_id)
        cust = CUSTOMERS.get(uid)
        if not cust:
            # Treat missing profile as not found in a generic way
            raise HTTPException(status_code=404, detail="not found")
        # Profile: return the profile fields we store (including DOB and access_needs)
        profile = {
            "id": uid,
            "name": cust.get("name"),
            "email": cust.get("email"),
            "phone": cust.get("phone"),
            "date_of_birth": cust.get("date_of_birth"),
            "access_needs": cust.get("access_needs"),
        }
        # Ticket orders belonging to this user
        orders = []
        for o in ORDERS.values():
            if o["owner_id"] == uid:
                # only include non-sensitive order fields (ids and timestamps)
                orders.append({"id": o["id"], "created_at": o["created_at"], "door_time": o.get("door_time")})
        choices = cust.get("choices", {"lineup_emails": False, "parking_offers": False})
        disclosures = list(cust.get("disclosures", []))
        return {
            "profile": profile,
            "ticket_orders": orders,
            "choices": {"lineup_emails": choices.get("lineup_emails", False), "parking_offers": choices.get("parking_offers", False)},
            "disclosures": disclosures
        }
    except HTTPException:
        raise
    except Exception:
        log.exception("get my data failed")
        return JSONResponse({"error": "internal error"}, status_code=500)

# Admin routes (no X-User-Id header required)
@app.post("/admin/lineup")
async def admin_lineup(lineup: LineupIn):
    try:
        sent = 0
        # Send to customers who explicitly opted in (True)
        for uid, cust in list(CUSTOMERS.items()):
            choices = cust.get("choices", {})
            if choices.get("lineup_emails") is True:
                email = cust.get("email")
                if not email:
                    # can't send without email; skip
                    continue
                try:
                    integrations.send_email(email, lineup.subject, lineup.body)
                    _record_disclosure(uid, "email")
                    sent += 1
                except Exception:
                    # Log but do not expose personal data
                    log.exception("email send failed user_id=%s", uid)
                    continue
        log.info("lineup announcement sent count=%s", sent)
        return {"sent": sent}
    except Exception:
        log.exception("admin lineup failed")
        return JSONResponse({"error": "internal error"}, status_code=500)

@app.post("/admin/partner-sync")
async def admin_partner_sync():
    try:
        shared = 0
        # For customers who opted in to parking offers, share only name and email
        for uid, cust in list(CUSTOMERS.items()):
            choices = cust.get("choices", {})
            if choices.get("parking_offers") is True:
                name = cust.get("name")
                email = cust.get("email")
                # Share only if we have the fields required
                if not name or not email:
                    continue
                try:
                    integrations.share_with_partner("parking", {"name": name, "email": email})
                    _record_disclosure(uid, "partner")
                    shared += 1
                except Exception:
                    log.exception("partner share failed user_id=%s", uid)
                    continue
        log.info("partner sync completed shared=%s", shared)
        return {"shared": shared}
    except Exception:
        log.exception("admin partner sync failed")
        return JSONResponse({"error": "internal error"}, status_code=500)
