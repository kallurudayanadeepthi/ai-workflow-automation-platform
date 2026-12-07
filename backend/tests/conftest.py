"""Shared test setup. pytest loads this file automatically."""

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.mock_enterprise.data_store import reset_store


@pytest.fixture
def client() -> TestClient:
    """A test client that calls the API in-process, with fresh mock data for every test."""
    reset_store()
    return TestClient(app)
