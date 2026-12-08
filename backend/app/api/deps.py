"""Shared FastAPI dependencies.

The engine and the approval service are created once at startup (see the
lifespan in main.py) and kept on app.state. Routes ask for them through
these functions, which tests can replace with app.dependency_overrides.
"""

from fastapi import Request

from app.approvals.service import ApprovalService
from app.engine.graph import WorkflowEngine
from app.llm.client import LLM


def get_engine(request: Request) -> WorkflowEngine:
    return request.app.state.engine


def get_approvals(request: Request) -> ApprovalService:
    return request.app.state.approvals


def get_llm(request: Request) -> LLM:
    return request.app.state.llm
