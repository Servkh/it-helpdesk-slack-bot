import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from helpdesk.analytics import Analytics  # noqa: E402
from helpdesk.config import Settings  # noqa: E402
from helpdesk.knowledge import KnowledgeBase, load_local  # noqa: E402


@pytest.fixture(scope="session")
def kb():
    return KnowledgeBase(load_local(ROOT / "kb"))


@pytest.fixture
def settings():
    return Settings()


@pytest.fixture
def analytics(tmp_path):
    return Analytics(tmp_path / "t.db")
