import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture
def application(tmp_path):
    return create_app(tmp_path / "expim.db")


@pytest.fixture
def client(application):
    with TestClient(application) as test_client:
        yield test_client


@pytest.fixture
def session(application, client):
    with application.state.session_factory() as db:
        yield db
