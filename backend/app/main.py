"""PyBuild API 入口。"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.database import init_db
from app.routers import builds, config, projects
from app.seed import seed_demo
from app.services.builder import worker

logging.basicConfig(level=logging.INFO)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    if settings.pybuild_seed_demo:
        seed_demo()
    await worker.start()
    try:
        yield
    finally:
        await worker.stop()


app = FastAPI(title="PyBuild · Python 多架构镜像打包平台", version="0.1.0", lifespan=lifespan)

origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
app.add_middleware(CORSMiddleware, allow_origins=origins or ["*"], allow_methods=["*"], allow_headers=["*"])

app.include_router(projects.router)
app.include_router(builds.router)
app.include_router(config.router)


@app.get("/api/health")
def health():
    return {"status": "ok", "dry_run": settings.pybuild_dry_run, "max_concurrency": settings.pybuild_max_concurrency}
