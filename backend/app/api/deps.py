"""Shared FastAPI dependencies.

The engine is created once at startup (see the lifespan in main.py) and
kept on app.state. Routes ask for it through get_engine, which tests can
replace with app.dependency_overrides.
"""

from fastapi import Request

from app.engine.graph import WorkflowEngine


def get_engine(request: Request) -> WorkflowEngine:
    return request.app.state.engine
