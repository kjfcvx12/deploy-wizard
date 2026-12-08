import os
from contextlib import contextmanager

import psycopg2
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

# 함께 배포(M8) 시험 앱 - 화면(React) + API(FastAPI) + PostgreSQL

app=FastAPI()


class Item_Create(BaseModel):
    name: str


# DB 커서 - 표가 없으면 만든다. 앱이 뜰 때는 DB 를 부르지 않아 DB 연결이 늦게 열려도 켜진다
@contextmanager
def db_cursor():
    connection=psycopg2.connect(os.environ["DATABASE_URL"], connect_timeout=5)
    try:
        with connection, connection.cursor() as cursor:
            cursor.execute("CREATE TABLE IF NOT EXISTS items (id serial PRIMARY KEY, name text NOT NULL)")
            yield cursor
    finally:
        connection.close()


# 상태 확인
@app.get("/")
def root():
    return {"service": "fullstack-test", "status": "ok"}


# 항목 목록
@app.get("/items")
def item_list():
    with db_cursor() as cursor:
        cursor.execute("SELECT id, name FROM items ORDER BY id")
        return [{"id": item_id, "name": name} for item_id, name in cursor.fetchall()]


# 항목 추가
@app.post("/items", status_code=201)
def item_create(item:Item_Create):
    with db_cursor() as cursor:
        cursor.execute("INSERT INTO items (name) VALUES (%s) RETURNING id", (item.name,))
        return {"id": cursor.fetchone()[0], "name": item.name}


# 게시판 목록 - /boards 로 부르면 /boards/ 로 이동한다
@app.get("/boards/")
def board_list():
    return {"boards": []}


# 바깥 사이트로 이동
@app.get("/out")
def out():
    return RedirectResponse("https://example.com")


# 로그인 - 쿠키는 /me 에서만 보낸다
@app.post("/login")
def login(response:Response):
    response.set_cookie("session_user", "tester", path="/me", httponly=True)
    return {"user": "tester"}


# 내 정보
@app.get("/me")
def me(request:Request):
    user=request.cookies.get("session_user")
    if not user:
        raise HTTPException(status_code=401, detail="로그인이 필요해요")
    return {"user": user}


# 서버가 갑자기 죽는 상황 - 자동 재시작을 확인할 때 쓴다
@app.get("/crash")
def crash():
    os._exit(1)
