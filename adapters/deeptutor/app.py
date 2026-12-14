"""Variant A. Start with upstream/deeptutor on PYTHONPATH (scripts/dev_web.py)."""

from deeptutor.api.main import app
from deeptutor.api.routers.auth import require_learning_surface
from fastapi import Depends, FastAPI

from .eval_lab import router
from .query_api import router as query_router

# Mounted applications do not inherit the parent's router dependencies.
harness = FastAPI(
    title="CodeTutor Harness",
    dependencies=[Depends(require_learning_surface)],
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
harness.include_router(router)
harness.include_router(query_router)
app.mount("/api/code-harness", harness)
