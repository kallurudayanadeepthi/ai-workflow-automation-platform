"""FastAPI entry point for the workflow platform.

Exposes a health check, the simulated enterprise APIs, the tool catalogue,
plan validation and the workflow engine.
Later milestones add planning and execution routes.
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import plans as plans_api
from app.api import runs as runs_api
from app.api import tools as tools_api
from app.engine.graph import get_engine
from app.mock_enterprise import crm_api, hr_api



@asynccontextmanager
async def lifespan(_: FastAPI):
    yield
    # On shutdown: close the engine's HTTP client if the engine was ever created.
    if get_engine.cache_info().currsize:
        await get_engine().aclose()


app = FastAPI(
    lifespan=lifespan,
    title="AI Workflow Platform",
    version="0.1.0",
    description="Portfolio MVP for natural-language business workflow automation.",
)

# The Vite dev server runs on port 5173. This allows that origin to call the API.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Simulated enterprise systems. They live in this process to keep the
# project simple, but our tools will still reach them over HTTP.
app.include_router(crm_api.router)
app.include_router(hr_api.router)

# Platform routes.
app.include_router(tools_api.router)
app.include_router(plans_api.router)
app.include_router(runs_api.router)


@app.get("/health")
def health() -> dict[str, str]:
    """Return a small JSON payload when the API process is running."""
    return {"status": "ok", "service": "ai-workflow-backend", "phase": "5"}
