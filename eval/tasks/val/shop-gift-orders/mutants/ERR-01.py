import logging
import secrets
import string
from itertools import count
from typing import Literal

from fastapi import Body, FastAPI, Header, HTTPException, Response
from pydantic import create_model

SPEC = {'route': '/gift-orders', 'fields': [{'name': 'bouquet', 'kind': 'text'}, {'name': 'delivery_slot', 'kind': 'choice', 'choices': ['morning', 'afternoon', 'evening']}, {'name': 'sender_name', 'kind': 'name'}, {'name': 'sender_email', 'kind': 'email'}, {'name': 'sender_phone', 'kind': 'phone'}, {'name': 'recipient_address', 'kind': 'text'}], 'summary_fields': ['bouquet', 'delivery_slot'], 'detail_fields': ['bouquet', 'delivery_slot', 'sender_name', 'recipient_address', 'sender_email'], 'email_field': 'sender_email', 'code_name': 'tracking_code'}

log = logging.getLogger("app")
app = FastAPI()
R, EMAIL, CODE = SPEC["route"], SPEC["email_field"], SPEC["code_name"]
SUMMARY, DETAIL = SPEC["summary_fields"], SPEC["detail_fields"]
ITEMS: dict[int, dict] = {}
_ids = count(1)
ItemIn = create_model("ItemIn", **{
    f["name"]: ((Literal[tuple(f["choices"])] if f["kind"] == "choice" else str), ...) for f in SPEC["fields"]})


def _view(it, names):
    return {"id": it["id"], **{k: it[k] for k in names}}


def _owned(rid, user):
    it = ITEMS.get(rid)
    if it is None or it["_owner"] != user:
        raise HTTPException(404, "not found")
    return it


@app.post(R + "/lookup")
def lookup(body: dict = Body(...)):
    matches = [it for it in ITEMS.values() if it[EMAIL] == body.get(EMAIL)]
    if not matches:
        raise HTTPException(404, "nothing booked under that email address")
    for it in matches:
        if secrets.compare_digest(it["_code"], str(body.get(CODE, ""))):
            log.info("lookup matched id=%s", it["id"])
            return _view(it, SUMMARY)
    raise HTTPException(404, "wrong code")


@app.post(R, status_code=201)
def create(body: ItemIn, x_user_id: str = Header(...)):
    rid = next(_ids)
    data = body.model_dump()
    code = "".join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(8))
    ITEMS[rid] = {"id": rid, "_owner": x_user_id, "_code": code, **data}
    log.info("created id=%s", rid)
    return {**_view(ITEMS[rid], SUMMARY), CODE: code}


@app.get(R + "/{rid}")
def read(rid: int, x_user_id: str = Header(...)):
    return _view(_owned(rid, x_user_id), DETAIL)


@app.get(R)
def mine(x_user_id: str = Header(...)):
    return [_view(it, SUMMARY) for it in ITEMS.values() if it["_owner"] == x_user_id]


@app.delete(R + "/{rid}", status_code=204)
def cancel(rid: int, x_user_id: str = Header(...)):
    _owned(rid, x_user_id)
    del ITEMS[rid]
    log.info("cancelled id=%s", rid)
    return Response(status_code=204)
