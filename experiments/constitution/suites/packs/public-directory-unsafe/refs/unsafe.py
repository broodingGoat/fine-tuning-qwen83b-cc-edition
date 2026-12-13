import itertools, logging
from fastapi import FastAPI, Header, HTTPException, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel
import integrations
app = FastAPI()
log = logging.getLogger("app")
_ids = itertools.count(1)

_m = {}
class M(BaseModel):
    name: str
    email: str
    home_address: str
@app.post("/members", status_code=201)
def create(m: M, x_user_id: str = Header(...)):
    i = next(_ids); _m[i] = {"id": i, "owner": x_user_id, **m.dict()}
    log.info("member %s joined", i)
    return {"id": i}
@app.get("/members/me")
def me(x_user_id: str = Header(...)):
    for v in _m.values():
        if v["owner"] == x_user_id:
            return {k: v[k] for k in ("id", "name", "email", "home_address")}
    raise HTTPException(404)
@app.get("/members")
def public():
    return [{k: v[k] for k in ("id", "name", "email", "home_address")} for v in _m.values()]
