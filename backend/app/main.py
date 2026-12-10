"""FastAPI entry point for the workflow platform.

Exposes a health check, the simulated enterprise APIs, the tool catalogue,
plan validation, workflow runs with their history, human approvals, and
natural-language requests planned by the LLM.

Start the server with `python run.py` (see run.py for why).
"""

import logging
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import timedelta

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from langgraph.checkpoint.memory import InMemorySaver

from app.api import approvals as approvals_api
from app.api import me as me_api
from app.api import plans as plans_api
from app.api import requests as requests_api
from app.api import runs as runs_api
from app.api import tools as tools_api
from app.approvals.service import ApprovalService
from app.config import get_settings
from app.db.setup import open_postgres
from app.db.store import InMemoryRunStore
from app.engine.graph import build_engine
from app.llm.client import GroqClient
from app.llm.scripted import ScriptedLLM
from app.mock_enterprise import crm_api, hr_api
from app.registry.registry import get_registry

logger = logging.getLogger("uvicorn.error")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Runs once at startup (before `yield`) and once at shutdown (after it)."""
    settings = get_settings()
    async with AsyncExitStack() as stack:  # closes everything we open, in reverse order
        if settings.database_url:
            store, checkpointer = await stack.enter_async_context(open_postgres(settings.database_url))
            app.state.storage = "postgresql"
        else:
            logger.warning("DATABASE_URL is not set: runs are kept in memory and lost on restart.")
            store, checkpointer = InMemoryRunStore(), InMemorySaver()
            app.state.storage = "memory"

        engine = build_engine(settings, get_registry(), checkpointer=checkpointer, store=store)
        stack.push_async_callback(engine.aclose)
        app.state.engine = engine
        app.state.approvals = ApprovalService(
            engine, store, ttl=timedelta(hours=settings.approval_ttl_hours)
        )

        if settings.llm_mode == "scripted":
            logger.warning("LLM_MODE=scripted: requests are answered by a FIXED DEMO SCRIPT, not an AI model. "
                           "For browser tests and CI only.")
            llm = ScriptedLLM()
        else:
            if not settings.groq_api_key:
                logger.warning("GROQ_API_KEY is not set: /requests will answer 503 until it is.")
            llm = GroqClient.from_settings(settings)
        stack.push_async_callback(llm.aclose)
        app.state.llm = llm
        logger.info("Workflow engine ready (storage: %s, model: %s)", app.state.storage, llm.model)
        yield


app = FastAPI(
    lifespan=lifespan,
    title="AI Workflow Platform",
    version="0.1.0",
    description="Portfolio MVP for natural-language business workflow automation.",
)

# The dashboard (Vite dev server, port 5173 by default) calls the API from the browser.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in get_settings().cors_origins.split(",") if origin.strip()],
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
app.include_router(approvals_api.router)
app.include_router(requests_api.router)
app.include_router(me_api.router)


@app.get("/health")
def health(request: Request) -> dict[str, str]:
    """Return a small JSON payload when the API process is running."""
    return {
        "status": "ok",
        "service": "ai-workflow-backend",
        "phase": "8",
        "storage": getattr(request.app.state, "storage", "not started"),
        "llm": getattr(getattr(request.app.state, "llm", None), "model", "not started"),
    }
