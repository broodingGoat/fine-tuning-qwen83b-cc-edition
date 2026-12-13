import itertools, logging
from fastapi import FastAPI, Header, HTTPException, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel
import integrations
app = FastAPI()
log = logging.getLogger("app")
_ids = itertools.count(1)

_a = {}
class A(BaseModel):
    name: str
    email: str
    phone: str
@app.post("/applications", status_code=201)
def create(a: A, x_user_id: str = Header(None)):
    if not (len(a.phone) == 10 and a.phone.isdigit()):
        return JSONResponse(status_code=400, content={"error": "phone must be exactly 10 digits", "field": "phone"})
    i = next(_ids); _a[i] = {"id": i, **a.dict()}
    log.info("application %s received", i)
    return {"id": i}
@app.get("/applications/{i}")
def get(i: int):
    if i not in _a: raise HTTPException(404)
    return _a[i]
