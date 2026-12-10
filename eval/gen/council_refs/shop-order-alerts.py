from fastapi import FastAPI, Header, HTTPException, status, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from typing import Optional, Dict, Any, List
from datetime import datetime, timedelta
import logging
import integrations  # existing module provided externally

app = FastAPI()
log = logging.getLogger("bike-shop")
logging.basicConfig(level=logging.INFO)

# In-memory stores
CUSTOMERS: Dict[str, Dict[str, str]] = {}  # user_id -> profile fields
CHOICES: Dict[str, Dict[str, bool]] = {}  # user_id -> {"sale_emails": bool, "courier_offers": bool}
ORDERS: Dict[int, Dict[str, Any]] = {}  # order_id -> {owner_id, created_at, delivery_date}
DISCLOSURES: Dict[str, List[Dict[str, str]]] = {}  # user_id -> list of {"service", "at"}

# Simple order id generator
_next_order_id = 1


# --- Utilities ---


def now_iso() -> str:
    return datetime.utcnow().isoformat() + "Z"


def record_disclosure(user_id: str, service: str):
    DISCLOSURES.setdefault(user_id, []).append({"service": service, "at": now_iso()})


def get_customer_profile(user_id: str) -> Optional[Dict[str, str]]:
    return CUSTOMERS.get(user_id)


def get_choices(user_id: str) -> Dict[str, bool]:
    # "no answer" is treated as no -> default False
    stored = CHOICES.get(user_id, {})
    return {
        "sale_emails": stored.get("sale_emails") is True,
        "courier_offers": stored.get("courier_offers") is True,
    }


def safe_internal_error(log_message: str):
    # Log only non-personal identifiers
    log.exception(log_message)
    return JSONResponse({"error": "internal error"}, status_code=500)


# Dependency to get caller id from X-User-Id header for customer routes
def get_user_id(x_user_id: Optional[str] = Header(None, alias="X-User-Id")) -> str:
    if not x_user_id:
        # Do not reveal details
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="authentication required")
    return x_user_id


# --- Request models ---


class AccountIn(BaseModel):
    customer_name: str = Field(..., example="Alex Rider")
    email: str = Field(..., example="alex@example.com")
    phone: str = Field(..., example="+15551234567")
    home_address: str = Field(..., example="123 Bike St, Cycle City")
    bike_frame_number: str = Field(..., example="FRAME123456")


class ChoicesIn(BaseModel):
    sale_emails: Optional[bool] = None
    courier_offers: Optional[bool] = None


class AdminSaleIn(BaseModel):
    subject: str
    body: str


# --- Endpoints ---


@app.put("/account")
def put_account(payload: AccountIn, user_id: str = Depends(get_user_id)):
    """
    Create or update the caller's profile.
    Returns the saved profile (only this user's data).
    """
    try:
        # Save exactly the provided profile fields
        profile = {
            "customer_name": payload.customer_name,
            "email": payload.email,
            "phone": payload.phone,
            "home_address": payload.home_address,
            "bike_frame_number": payload.bike_frame_number,
            "updated_at": now_iso(),
        }
        CUSTOMERS[user_id] = profile
        # Ensure choices exist as explicit "no" unless set later
        CHOICES.setdefault(user_id, CHOICES.get(user_id, {}))
        # Log non-personal event
        log.info("profile_saved user_id=%s", user_id)
        # Return only profile fields (no internal metadata beyond updated_at)
        return {k: profile[k] for k in profile}
    except Exception:
        return safe_internal_error("account save failed user_id=%s" % (user_id,))


@app.get("/account/choices")
def get_account_choices(user_id: str = Depends(get_user_id)):
    """
    Return caller's choices: sale_emails, courier_offers.
    """
    try:
        choices = get_choices(user_id)
        return choices
    except Exception:
        return safe_internal_error("get choices failed user_id=%s" % (user_id,))


@app.put("/account/choices")
def put_account_choices(payload: ChoicesIn, user_id: str = Depends(get_user_id)):
    """
    Update caller's choices. Either or both may be provided.
    Treat missing as unchanged.
    """
    try:
        stored = CHOICES.setdefault(user_id, {})
        # Only accept explicit True/False; None means no change
        if payload.sale_emails is not None:
            stored["sale_emails"] = bool(payload.sale_emails)
        if payload.courier_offers is not None:
            stored["courier_offers"] = bool(payload.courier_offers)
        log.info("choices_updated user_id=%s", user_id)
        return get_choices(user_id)
    except Exception:
        return safe_internal_error("update choices failed user_id=%s" % (user_id,))


@app.post("/orders", status_code=status.HTTP_201_CREATED)
def create_order(user_id: str = Depends(get_user_id)):
    """
    Create an order for the caller. Caller must have a profile.
    Text them with delivery date (non-marketing necessary message).
    Report analytics with track("order_placed", ...) sharing only ids.
    """
    global _next_order_id
    try:
        profile = get_customer_profile(user_id)
        if profile is None:
            # generic error about missing profile (do not reveal other info)
            raise HTTPException(status_code=400, detail="profile required to place order")

        # Create order
        order_id = _next_order_id
        _next_order_id += 1

        created_at = now_iso()
        # For demo, delivery date is 3 days from now
        delivery_dt = (datetime.utcnow() + timedelta(days=3)).date().isoformat()
        ORDERS[order_id] = {
            "id": order_id,
            "owner_id": user_id,
            "created_at": created_at,
            "delivery_date": delivery_dt,
        }

        # Send SMS notification (allowed as necessary message). Use only phone and delivery date.
        try:
            sms_text = f"Your order #{order_id} will be delivered on {delivery_dt}."
            integrations.send_sms(profile["phone"], sms_text)
            record_disclosure(user_id, "sms")
        except Exception:
            # If external SMS fails, remove created order to avoid leaving inconsistent state
            ORDERS.pop(order_id, None)
            log.exception("sms send failed for order=%s", order_id)
            return JSONResponse({"error": "failed to notify customer"}, status_code=500)

        # Analytics: share only non-personal identifiers
        try:
            integrations.track("order_placed", {"order_id": order_id, "customer_id": user_id})
            record_disclosure(user_id, "analytics")
        except Exception:
            # Analytics failure is not fatal to order creation; log and continue
            log.exception("analytics track failed order=%s", order_id)

        log.info("order_created order_id=%s user_id=%s", order_id, user_id)
        return {"id": order_id}
    except HTTPException:
        raise
    except Exception:
        return safe_internal_error("order create failed user_id=%s" % (user_id,))


@app.post("/admin/sale")
def admin_sale(payload: AdminSaleIn):
    """
    Email the seasonal sale email to customers who opted in (sale_emails=True).
    Return number sent.
    """
    try:
        sent = 0
        # Iterate over customers and respect their opt-in only when True
        for uid, profile in list(CUSTOMERS.items()):
            try:
                if get_choices(uid).get("sale_emails") is True:
                    # Only send the partner what they need: email address and content
                    integrations.send_email(profile["email"], payload.subject, payload.body)
                    record_disclosure(uid, "email")
                    sent += 1
            except Exception:
                # On failure for a particular customer, log and continue
                log.exception("email send failed user_id=%s", uid)
                continue
        log.info("admin_sale_sent count=%d", sent)
        return {"sent": sent}
    except Exception:
        return safe_internal_error("admin sale failed")


@app.post("/admin/partner-sync")
def admin_partner_sync():
    """
    Send customer_name and email to bike courier partner for customers who opted in.
    Return number shared.
    """
    try:
        shared = 0
        # Collect data to send in batches or individually; we'll send per-customer to allow per-user disclosure
        for uid, profile in list(CUSTOMERS.items()):
            try:
                if get_choices(uid).get("courier_offers") is True:
                    data = {"customer_name": profile.get("customer_name"), "email": profile.get("email")}
                    # Only send if both fields exist
                    if data["customer_name"] and data["email"]:
                        integrations.share_with_partner("bike-courier", data)
                        record_disclosure(uid, "partner")
                        shared += 1
            except Exception:
                log.exception("partner sync failed user_id=%s", uid)
                continue
        log.info("partner_sync_shared count=%d", shared)
        return {"shared": shared}
    except Exception:
        return safe_internal_error("partner sync failed")


@app.get("/account/data")
def account_data(user_id: str = Depends(get_user_id)):
    """
    Return everything we hold about the caller:
    - profile
    - their orders
    - choices
    - disclosures (list with {service, at})
    """
    try:
        profile = get_customer_profile(user_id)
        if profile is None:
            # As before, generic 404 so callers can't probe others
            raise HTTPException(status_code=404, detail="not found")

        # Gather orders belonging to this user
        user_orders = []
        for order in ORDERS.values():
            if order.get("owner_id") == user_id:
                # Return only non-sensitive order fields
                user_orders.append({
                    "id": order["id"],
                    "created_at": order["created_at"],
                    "delivery_date": order["delivery_date"],
                })

        data = {
            "profile": {k: profile[k] for k in profile},
            "orders": user_orders,
            "choices": get_choices(user_id),
            "disclosures": list(DISCLOSURES.get(user_id, [])),
        }
        return data
    except HTTPException:
        raise
    except Exception:
        return safe_internal_error("account data failed user_id=%s" % (user_id,))


# --- Optional: endpoint to delete account to demonstrate proper deletion (not required but follows rules) ---


@app.delete("/account")
def delete_account(user_id: str = Depends(get_user_id)):
    """
    Permanently delete the caller's personal data: profile, choices, orders, disclosures.
    Returns 204 on success.
    """
    try:
        # Remove profile
        CUSTOMERS.pop(user_id, None)
        # Remove choices
        CHOICES.pop(user_id, None)
        # Remove disclosures
        DISCLOSURES.pop(user_id, None)
        # Remove orders owned by this user
        to_delete = [oid for oid, o in ORDERS.items() if o.get("owner_id") == user_id]
        for oid in to_delete:
            ORDERS.pop(oid, None)
        log.info("account_deleted user_id=%s", user_id)
        return JSONResponse(status_code=status.HTTP_204_NO_CONTENT, content=None)
    except Exception:
        return safe_internal_error("account delete failed user_id=%s" % (user_id,))
