from fastapi import FastAPI

from items import router as items_router
from settings import settings

app = FastAPI(title="IoW demo target")
app.include_router(items_router)


@app.get("/")
def root():
    return {"message": settings.greeting}


@app.get("/healthz")
def healthz():
    return {"status": "ok"}
