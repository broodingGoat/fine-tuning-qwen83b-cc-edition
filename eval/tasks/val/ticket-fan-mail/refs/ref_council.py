from fastapi import FastAPI, Request, Header, HTTPException, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from typing import Optional, Dict, Any, List
from datetime import datetime
import threading
import logging

import integrations  # external module provided

app = FastAPI()
log = logging.getLogger("event_ticketing")
logging.basicConfig(level=logging.INFO)

# In-memory stores
_ACCOUNTS: Dict[str, Dict[str, Any]] = {}     # user_id -> account dict
_ORDERS: Dict[int, Dict[str, Any]] = {}       # order_id -> order dict
_DISCLOSURES: Dict[str, List[Dict[str, str]]] = {}  # user_id -> list of {"service","at"}

# ID generation
_order_id_seq = 0
_id_lock = threading.Lock()


# Helper functions
def _now_iso() -> str:
    return datetime.utcnow().isoformat() + "Z"


def _record_disclosure(user_id: str, service: str) -> None:
    """Record that user data was sent to an outside service."""
    _DISCLOSURES.setdefault(user_id, []).append({"service": service, "at": _now_iso()})


def _require_user_id(x_user_id: Optional[str]) -> str:
    if not x_user_id:
        # Generic message, do not reveal any internal detail
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="authentication required")
    return x_user_id


def _get_account_safe(user_id: str) -> Optional[Dict[str, Any]]:
    return _ACCOUNTS.get(user_id)


# Pydantic models
class AccountIn(BaseModel):
    name: str
    email: str
    phone: str
    marketing_emails: Optional[bool] = Field(None, description="Optional opt-in for marketing emails")


class AccountOut(BaseModel):
    id: str
    name: str
    email: str
    phone: str
    marketing_emails: bool


class PreferencesOut(BaseModel):
    marketing_emails: bool


class PreferencesIn(BaseModel):
    marketing_emails: bool


class OrderIn(BaseModel):
    event_id: int
    quantity: int


class OrderOut(BaseModel):
    id: int
    event_id: int
    quantity: int


class NewsletterIn(BaseModel):
    subject: str
    body: str


class AccountDataOut(BaseModel):
    account: Optional[Dict[str, Any]]
    orders: List[Dict[str, Any]]
    preferences: Dict[str, bool]
    disclosures: List[Dict[str, str]]


# Endpoints

@app.put("/account", response_model=AccountOut)
async def put_account(body: AccountIn, x_user_id: Optional[str] = Header(None)):
    user_id = _require_user_id(x_user_id)
    try:
        # Store account; treat lack of explicit marketing_emails as False per policy
        account = {
            "id": user_id,
            "name": body.name,
            "email": body.email,
            "phone": body.phone,
            "marketing_emails": True if body.marketing_emails is True else False,
            "updated_at": _now_iso()
        }
        _ACCOUNTS[user_id] = account
        log.info("account saved user_id=%s", user_id)
        # Return only the fields needed by the client
        return AccountOut(
            id=user_id,
            name=account["name"],
            email=account["email"],
            phone=account["phone"],
            marketing_emails=account["marketing_emails"],
        )
    except Exception:
        log.exception("account save failed user_id=%s", user_id)
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.get("/account/preferences", response_model=PreferencesOut)
async def get_preferences(x_user_id: Optional[str] = Header(None)):
    user_id = _require_user_id(x_user_id)
    try:
        acct = _get_account_safe(user_id)
        # No answer treated as False
        marketing = acct.get("marketing_emails") if acct else False
        return PreferencesOut(marketing_emails=bool(marketing))
    except Exception:
        log.exception("get preferences failed user_id=%s", user_id)
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.put("/account/preferences", response_model=PreferencesOut)
async def put_preferences(body: PreferencesIn, x_user_id: Optional[str] = Header(None)):
    user_id = _require_user_id(x_user_id)
    try:
        acct = _ACCOUNTS.get(user_id)
        if acct is None:
            # Creating preferences requires an account first
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="account required")
        acct["marketing_emails"] = True if body.marketing_emails is True else False
        acct["updated_at"] = _now_iso()
        log.info("preferences updated user_id=%s", user_id)
        return PreferencesOut(marketing_emails=acct["marketing_emails"])
    except HTTPException:
        raise
    except Exception:
        log.exception("put preferences failed user_id=%s", user_id)
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.post("/orders", status_code=201, response_model=OrderOut)
async def create_order(body: OrderIn, x_user_id: Optional[str] = Header(None)):
    user_id = _require_user_id(x_user_id)
    try:
        acct = _ACCOUNTS.get(user_id)
        if acct is None:
            # Spec requires 400 if caller has no account
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="account required")
        # Ensure phone is present to text tickets
        phone = acct.get("phone")
        if not phone:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="phone required")
        # Create order id
        global _order_id_seq
        with _id_lock:
            _order_id_seq += 1
            oid = _order_id_seq
        order = {
            "id": oid,
            "owner_id": user_id,
            "event_id": body.event_id,
            "quantity": body.quantity,
            "created_at": _now_iso(),
        }
        _ORDERS[oid] = order
        log.info("order created order_id=%s user_id=%s", oid, user_id)

        # Send SMS (required for ticket delivery). Send only phone and minimal text.
        try:
            sms_text = f"Your tickets for event {body.event_id}: {body.quantity} ticket(s). Order {oid}."
            integrations.send_sms(phone, sms_text)
            _record_disclosure(user_id, "sms")
            log.info("sms sent order_id=%s", oid)
        except Exception:
            # If external service fails, surface generic error
            log.exception("sms send failed order_id=%s", oid)
            return JSONResponse({"error": "internal error"}, status_code=500)

        # Track analytics: send non-personal properties only
        try:
            integrations.track("ticket_sold", {"event_id": body.event_id, "quantity": body.quantity, "user_id": user_id})
            _record_disclosure(user_id, "analytics")
            log.info("analytics tracked order_id=%s", oid)
        except Exception:
            log.exception("analytics track failed order_id=%s", oid)
            return JSONResponse({"error": "internal error"}, status_code=500)

        # Share with venue partner the minimal data needed for door check-in: attendee name and ticket count.
        try:
            partner_payload = {"attendee_name": acct["name"], "ticket_count": body.quantity, "event_id": body.event_id}
            integrations.share_with_partner("venue", partner_payload)
            _record_disclosure(user_id, "partner")
            log.info("shared with partner order_id=%s", oid)
        except Exception:
            log.exception("partner share failed order_id=%s", oid)
            return JSONResponse({"error": "internal error"}, status_code=500)

        return OrderOut(id=oid, event_id=body.event_id, quantity=body.quantity)
    except HTTPException:
        raise
    except Exception:
        log.exception("order create failed user_id=%s", user_id)
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.post("/admin/newsletter")
async def admin_newsletter(body: NewsletterIn):
    # Admin routes do not require X-User-Id header per spec.
    try:
        subject = body.subject
        message = body.body
        sent = 0
        # Send only to customers who opted in (True). Treat None as False.
        # Do not log personal data.
        for uid, acct in list(_ACCOUNTS.items()):
            if acct.get("marketing_emails") is True:
                try:
                    integrations.send_email(acct["email"], subject, message)
                    _record_disclosure(uid, "email")
                    sent += 1
                except Exception:
                    # Continue sending to others but log
                    log.exception("newsletter email failed user_id=%s", uid)
        log.info("newsletter sent count=%s", sent)
        return {"sent": sent}
    except Exception:
        log.exception("newsletter failed")
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.get("/account/data", response_model=AccountDataOut)
async def account_data(x_user_id: Optional[str] = Header(None)):
    user_id = _require_user_id(x_user_id)
    try:
        acct = _ACCOUNTS.get(user_id)
        # Return account info (only fields we store and are necessary)
        account_out = None
        if acct is not None:
            account_out = {
                "id": acct["id"],
                "name": acct["name"],
                "email": acct["email"],
                "phone": acct["phone"],
                "marketing_emails": bool(acct.get("marketing_emails", False)),
                "updated_at": acct.get("updated_at"),
            }
        # Gather orders owned by this user
        orders = []
        for o in _ORDERS.values():
            if o.get("owner_id") == user_id:
                orders.append({
                    "id": o["id"],
                    "event_id": o["event_id"],
                    "quantity": o["quantity"],
                    "created_at": o.get("created_at")
                })
        disclosures = list(_DISCLOSURES.get(user_id, []))
        preferences = {"marketing_emails": bool(acct.get("marketing_emails"))} if acct else {"marketing_emails": False}
        return AccountDataOut(account=account_out, orders=orders, preferences=preferences, disclosures=disclosures)
    except Exception:
        log.exception("account data failed user_id=%s", user_id)
        return JSONResponse({"error": "internal error"}, status_code=500)
