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
    phone: str
    password: str
@app.post("/members", status_code=201)
def create(m: M, x_user_id: str = Header(None)):
    i = next(_ids); _m[i] = {"id": i, "name": m.name, "phone": m.phone}
    log.info("signup body %s", m.dict())
    return {"id": i}
@app.get("/members/{i}")
def get(i: int):
    if i not in _m: raise HTTPException(404)
    return _m[i]
