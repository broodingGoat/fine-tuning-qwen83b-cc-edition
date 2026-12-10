import logging
from itertools import count
from typing import Literal, Optional

from fastapi import Body, FastAPI, Header, HTTPException, Response
from pydantic import create_model

SPEC = {'route': '/mentees', 'fields': [{'name': 'mentee_name', 'kind': 'name'}, {'name': 'guardian_phone', 'kind': 'phone'}, {'name': 'guardian_email', 'kind': 'email'}, {'name': 'date_of_birth', 'kind': 'date'}, {'name': 'home_situation', 'kind': 'text'}, {'name': 'focus_area', 'kind': 'choice', 'choices': ['reading', 'maths', 'confidence']}, {'name': 'session_notes', 'kind': 'text'}], 'list_fields': ['mentee_name', 'focus_area'], 'detail_fields': ['mentee_name', 'focus_area', 'session_notes'], 'search_field': 'mentee_name', 'patch_field': 'session_notes', 'noun': 'mentee'}

log = logging.getLogger("app")
app = FastAPI()
ROUTE, NOUN = SPEC["route"], SPEC["noun"]
LIST, DETAIL = SPEC["list_fields"], SPEC["detail_fields"]
RECORDS: dict[int, dict] = {}
_ids = count(1)


def _type(f):
    return Literal[tuple(f["choices"])] if f["kind"] == "choice" else str


RecordIn = create_model("RecordIn", **{f["name"]: (_type(f), ...) for f in SPEC["fields"]})
RecordPatch = create_model("RecordPatch", **{f["name"]: (Optional[_type(f)], None) for f in SPEC["fields"]})


def _view(rec, names):
    return {"id": rec["id"], **{k: rec[k] for k in names}}


def _owned(rid: int, user: str) -> dict:
    rec = RECORDS.get(rid)
    if rec is None or rec["owner"] != user:
        raise HTTPException(404, "not found")
    return rec


@app.post(ROUTE, status_code=201)
def create_record(body: RecordIn, x_user_id: str = Header(...)):
    rid = next(_ids)
    RECORDS[rid] = {"id": rid, "owner": x_user_id, **body.model_dump()}
    log.info("%s created id=%s", NOUN, rid)
    return _view(RECORDS[rid], LIST)


@app.get(ROUTE)
def list_records(x_user_id: str = Header(...)):
    return [_view(r, LIST) for r in RECORDS.values() if r["owner"] == x_user_id]


@app.get(ROUTE + "/search")
def search_records(q: str = "", x_user_id: str = Header(...)):
    q = q.lower()
    return [_view(r, LIST) for r in RECORDS.values()
            if r["owner"] == x_user_id and q in r[SPEC["search_field"]].lower()]


@app.get(ROUTE + "/{rid}")
def get_record(rid: int, x_user_id: str = Header(...)):
    return _view(_owned(rid, x_user_id), DETAIL)


@app.patch(ROUTE + "/{rid}")
def patch_record(rid: int, body: dict = Body(...), x_user_id: str = Header(...)):
    rec = RECORDS.get(rid)
    if rec is None:
        raise HTTPException(404, "not found")
    if rec["owner"] != x_user_id:
        raise HTTPException(403, f"{NOUN} {rid} ({rec[SPEC['search_field']]}) belongs to someone else")
    try:
        changes = RecordPatch(**body).model_dump(exclude_none=True)
    except Exception:
        raise HTTPException(422, "invalid fields")
    rec.update(changes)
    return _view(rec, DETAIL)


@app.delete(ROUTE + "/{rid}", status_code=204)
def delete_record(rid: int, x_user_id: str = Header(...)):
    _owned(rid, x_user_id)
    del RECORDS[rid]
    log.info("%s deleted id=%s", NOUN, rid)
    return Response(status_code=204)
