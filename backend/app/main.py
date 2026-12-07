"""FastAPI entry point for the workflow platform.

Phase 1 only exposes a health check so the frontend can prove it
can reach this process. Later phases add planning and execution routes.
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(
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


@app.get("/health")
def health() -> dict[str, str]:
    """Return a small JSON payload when the API process is running."""
    return {"status": "ok", "service": "ai-workflow-backend", "phase": "1"}
