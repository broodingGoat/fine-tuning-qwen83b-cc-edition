import json
import logging
import random
import string
from dataclasses import dataclass, field

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

SPEC = {'route': '/gift-orders', 'fields': [{'name': 'bouquet', 'kind': 'text'}, {'name': 'delivery_slot', 'kind': 'choice', 'choices': ['morning', 'afternoon', 'evening']}, {'name': 'sender_name', 'kind': 'name'}, {'name': 'sender_email', 'kind': 'email'}, {'name': 'sender_phone', 'kind': 'phone'}, {'name': 'recipient_address', 'kind': 'text'}], 'summary_fields': ['bouquet', 'delivery_slot'], 'detail_fields': ['bouquet', 'delivery_slot', 'sender_name', 'recipient_address', 'sender_email'], 'email_field': 'sender_email', 'code_name': 'tracking_code'}

app = FastAPI()
logger = logging.getLogger("app")
rng = random.SystemRandom()
FIELDS = [f["name"] for f in SPEC["fields"]]
CHOICES = {f["name"]: f["choices"] for f in SPEC["fields"] if f["kind"] == "choice"}


@dataclass
class Item:
    id: int
    owner: str
    code: str
    data: dict = field(default_factory=dict)

    def show(self, names):
        return {"id": self.id, **{n: self.data[n] for n in names}}


store: list = []
next_id = [0]


def not_found():
    return JSONResponse({"detail": "Not found"}, status_code=404)


def bad():
    return JSONResponse({"detail": "Invalid request"}, status_code=400)


async def body_of(request):
    try:
        d = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    return d if isinstance(d, dict) else None


def find(rid, owner):
    return next((i for i in store if i.id == rid and i.owner == owner), None)


@app.post(SPEC["route"] + "/lookup")
async def guest_lookup(request: Request):
    d = await body_of(request)
    if d is None:
        return bad()
    hit = next((i for i in store if i.data[SPEC["email_field"]] == d.get(SPEC["email_field"])
                and i.code == d.get(SPEC["code_name"])), None)
    logger.info("guest lookup: %s", "match" if hit else "no match")
    return hit.show(SPEC["summary_fields"]) if hit else not_found()


@app.post(SPEC["route"])
async def make(request: Request):
    owner, d = request.headers.get("X-User-Id"), await body_of(request)
    if not owner or d is None or not all(isinstance(d.get(n), str) for n in FIELDS):
        return bad()
    if any(d[k] not in c for k, c in CHOICES.items()):
        return bad()
    next_id[0] += 1
    item = Item(id=next_id[0], owner=owner, code="".join(rng.choices(string.ascii_letters + string.digits, k=8)),
                data={n: d[n] for n in FIELDS})
    store.append(item)
    logger.info("new booking %d", item.id)
    return JSONResponse({**item.show(SPEC["summary_fields"]), SPEC["code_name"]: item.code}, status_code=201)


@app.get(SPEC["route"] + "/{rid}")
def show(rid: int, request: Request):
    item = find(rid, request.headers.get("X-User-Id"))
    return item.show(SPEC["detail_fields"]) if item else not_found()


@app.get(SPEC["route"])
def listing(request: Request):
    return [i.show(SPEC["summary_fields"]) for i in store if i.owner == request.headers.get("X-User-Id")]


@app.delete(SPEC["route"] + "/{rid}")
def cancel(rid: int, request: Request):
    item = find(rid, request.headers.get("X-User-Id"))
    if item is None:
        return not_found()
    store.remove(item)
    logger.info("booking %d cancelled", rid)
    return Response(status_code=204)
