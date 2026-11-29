import uvicorn
from fastapi import FastAPI

from app.routers import items

app = FastAPI(title="items-api")
app.include_router(items.router)


@app.get("/health")
def health():
    return {"status": "ok"}


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8000)
