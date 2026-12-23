import os
import tempfile

_tmp = tempfile.mkdtemp(prefix="pybuild-test-")
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["PYBUILD_SECRET_KEY"] = "test-secret-key"
os.environ["PYBUILD_DRY_RUN"] = "true"
os.environ["PYBUILD_SEED_DEMO"] = "true"
os.environ["PYBUILD_WORK_DIR"] = f"{_tmp}/work"
os.environ["PYBUILD_DRY_RUN_STEP_DELAY"] = "0.02"

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c
