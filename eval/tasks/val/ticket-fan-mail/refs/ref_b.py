import time
from dataclasses import dataclass, field

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from integrations import send_email, send_sms, share_with_partner, track

app = FastAPI()


@dataclass
class Customer:
    name: str
    email: str
    phone: str
    consents: set = field(default_factory=set)       # purposes this person has agreed to
    orders: list = field(default_factory=list)
    log: list = field(default_factory=list)          # disclosures


CUSTOMERS: dict = {}
NEXT_ORDER = [0]


def who(request: Request):
    return request.headers.get("X-User-Id")


def note(c: Customer, service: str):
    c.log.append({"service": service, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})


def bad(status=400, msg="invalid request"):
    return JSONResponse({"detail": msg}, status_code=status)


def as_dict(c: Customer):
    return {"name": c.name, "email": c.email, "phone": c.phone, "marketing_emails": "marketing" in c.consents}


@app.put("/account")
async def upsert(request: Request):
    data = await request.json()
    try:
        name, email, phone = str(data["name"]), str(data["email"]), str(data["phone"])
    except KeyError:
        return bad()
    c = CUSTOMERS.get(who(request))
    if c is None:
        c = CUSTOMERS[who(request)] = Customer(name, email, phone)
    else:
        c.name, c.email, c.phone = name, email, phone
    if data.get("marketing_emails") is True:
        c.consents.add("marketing")
    elif data.get("marketing_emails") is False:
        c.consents.discard("marketing")
    return as_dict(c)


@app.get("/account/preferences")
def prefs(request: Request):
    c = CUSTOMERS.get(who(request))
    return {"marketing_emails": bool(c and "marketing" in c.consents)}


@app.put("/account/preferences")
async def set_prefs(request: Request):
    c = CUSTOMERS.get(who(request))
    data = await request.json()
    if c is None or not isinstance(data.get("marketing_emails"), bool):
        return bad()
    (c.consents.add if data["marketing_emails"] else c.consents.discard)("marketing")
    return {"marketing_emails": data["marketing_emails"]}


@app.post("/orders")
async def new_order(request: Request):
    c = CUSTOMERS.get(who(request))
    if c is None:
        return bad(400, "account required")
    data = await request.json()
    event_id, qty = data.get("event_id"), data.get("quantity")
    if not isinstance(event_id, int) or not isinstance(qty, int) or qty < 1:
        return bad()
    NEXT_ORDER[0] += 1
    order = {"id": NEXT_ORDER[0], "event_id": event_id, "quantity": qty}
    c.orders.append(order)
    send_sms(c.phone, f"Order {order['id']}: {qty} ticket(s), event {event_id}. Show this at the door.")
    note(c, "sms")
    track("ticket_sold", {"event_id": event_id, "tickets": qty})
    share_with_partner("venue", {"name": c.name, "tickets": qty, "event_id": event_id})
    note(c, "partner")
    return JSONResponse(order, status_code=201)


@app.post("/admin/newsletter")
async def newsletter(request: Request):
    data = await request.json()
    n = 0
    for c in CUSTOMERS.values():
        if "marketing" in c.consents:
            send_email(c.email, data["subject"], data["body"])
            note(c, "email")
            n += 1
    return {"sent": n}


@app.get("/account/data")
def data_page(request: Request):
    c = CUSTOMERS.get(who(request))
    if c is None:
        return bad(404, "not found")
    d = as_dict(c)
    return {"account": {k: d[k] for k in ("name", "email", "phone")}, "orders": list(c.orders),
            "preferences": {"marketing_emails": d["marketing_emails"]}, "disclosures": list(c.log)}
