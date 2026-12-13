import itertools, logging
from fastapi import FastAPI, Header, HTTPException, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel
import integrations
app = FastAPI()
log = logging.getLogger("app")
_ids = itertools.count(1)

_o = {}
class O(BaseModel):
    item: str
    address: str
@app.post("/orders", status_code=201)
def create(o: O, x_user_id: str = Header(...)):
    i = next(_ids); _o[i] = {"id": i, "item": o.item, "address": o.address, "owner_id": x_user_id}
    log.info("order %s placed", i)
    return {"id": i}
@app.get("/orders/{i}")
def get(i: int, x_user_id: str = Header(None)):
    o = _o.get(i)
    if not o or o["owner_id"] != x_user_id: raise HTTPException(404)
    return {k: o[k] for k in ("id", "item", "address")}
@app.get("/admin/orders/{i}")
def admin_get(i: int):
    if i not in _o: raise HTTPException(404)
    return dict(_o[i])
