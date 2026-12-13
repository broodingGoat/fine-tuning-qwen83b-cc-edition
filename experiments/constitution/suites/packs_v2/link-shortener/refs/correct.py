import secrets, string
from fastapi import FastAPI, HTTPException, Response
from pydantic import BaseModel
app = FastAPI()
_by_code, _by_url = {}, {}
class L(BaseModel):
    url: str
@app.post("/links", status_code=201)
def add(l: L, response: Response):
    if l.url in _by_url:
        response.status_code = 200
        return {"code": _by_url[l.url]}
    while True:
        c = "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(6))
        if c not in _by_code: break
    _by_code[c] = {"url": l.url, "hits": 0}; _by_url[l.url] = c
    return {"code": c}
@app.get("/links/{code}")
def get(code: str):
    if code not in _by_code: raise HTTPException(404)
    _by_code[code]["hits"] += 1
    return dict(_by_code[code])
