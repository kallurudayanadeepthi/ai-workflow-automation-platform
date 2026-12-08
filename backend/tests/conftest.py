"""Shared test setup. pytest loads this file automatically."""

import asyncio
import sys
from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.mock_enterprise.data_store import reset_store
from app.registry.base import ToolContext
from app.registry.registry import ToolRegistry, build_default_registry


@pytest.fixture
def client() -> TestClient:
    """A test client that calls the API in-process, with fresh mock data for every test."""
    reset_store()
    return TestClient(app)


# psycopg's async mode needs a SelectorEventLoop; Windows defaults to Proactor.
LOOP_OPTIONS = {"loop_factory": asyncio.SelectorEventLoop} if sys.platform == "win32" else {}


@pytest.fixture
def anyio_backend():
    """Run async tests on asyncio (anyio's pytest plugin ships with FastAPI)."""
    return ("asyncio", LOOP_OPTIONS)


@pytest.fixture
async def tool_ctx() -> AsyncIterator[ToolContext]:
    """A ToolContext whose HTTP client talks to the app in memory.

    Tools make real HTTP requests, but ASGITransport delivers them straight
    to the FastAPI app instead of over the network, so no server is needed.
    """
    reset_store()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as http:
        yield ToolContext(http=http)


@pytest.fixture
def registry() -> ToolRegistry:
    return build_default_registry()
