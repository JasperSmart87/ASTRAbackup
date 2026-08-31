"""
conftest.py — Pytest configuration and shared fixtures for ASTRA tests.

Provides reusable test fixtures for:
- Mock LLM client (deterministic responses)
- Temporary workspace directories
- In-memory memory store (no ChromaDB dependency)
- Mock state managers
- Configuration overrides
"""

import pytest
import tempfile
import shutil
from pathlib import Path
from typing import Generator, Dict, Any, List
from unittest.mock import Mock, MagicMock


# ==================================================================================
# LLM Fixtures (Deterministic Responses)
# ==================================================================================

@pytest.fixture
def mock_llm():
    """Mock LLM client that returns deterministic responses."""
    mock = Mock()

    # Default responses for common queries
    responses = {
        "test": "Mock LLM response for test prompt",
        "code": "def test(): pass",
        "error": "Error response from mock LLM",
    }

    def query(prompt: str, system: str = None, temp: float = 0.7, history=None) -> str:
        # Simple matching: return response if key is in prompt
        for key, response in responses.items():
            if key in prompt.lower():
                return response
        return "Default mock LLM response"

    def vision(prompt: str, base64_jpeg: str, temp: float = None) -> str:
        return "Mock vision response: image processing disabled for tests"

    mock.query = query
    mock.vision = vision
    return mock


@pytest.fixture
def mock_llm_chain():
    """Mock LLM that returns sequential responses (useful for multi-turn)."""
    responses = iter([
        "First response",
        "Second response",
        "Third response",
    ])

    mock = Mock()
    mock.query = lambda **kwargs: next(responses, "Fallback response")
    mock.vision = lambda **kwargs: "Mock vision"
    return mock


# ==================================================================================
# Workspace Fixtures
# ==================================================================================

@pytest.fixture
def temp_workspace() -> Generator[Path, None, None]:
    """
    Create a temporary workspace directory that's cleaned up after the test.

    Yields:
        Path object pointing to temporary directory
    """
    workspace = Path(tempfile.mkdtemp(prefix="astra_test_"))
    try:
        yield workspace
    finally:
        shutil.rmtree(workspace, ignore_errors=True)


@pytest.fixture
def workspace_with_files(temp_workspace) -> Generator[Path, None, None]:
    """Create a workspace with some sample files for testing."""
    # Create sample files
    (temp_workspace / "test.py").write_text("def hello(): return 'world'\n")
    (temp_workspace / "data.txt").write_text("Sample data for testing\n")
    (temp_workspace / "subdir").mkdir()
    (temp_workspace / "subdir" / "nested.txt").write_text("Nested file\n")

    yield temp_workspace


# ==================================================================================
# Memory/Vessel Fixtures
# ==================================================================================

@pytest.fixture
def in_memory_vessel():
    """
    In-memory mock of the Vessel (memory store) without ChromaDB dependency.

    Supports:
    - add_memory()
    - get_context_box()
    - get_by_status()
    - update_metadata()
    """
    class InMemoryVessel:
        def __init__(self):
            self.memories: List[Dict[str, Any]] = []
            self._id_counter = 0

        def add_memory(
            self,
            text: str,
            source: str = "test",
            status: str = "TRUE"
        ) -> str:
            """Add a memory and return its ID."""
            mem_id = f"test_{self._id_counter}"
            self._id_counter += 1
            self.memories.append({
                "id": mem_id,
                "text": text,
                "source": source,
                "status": status,
                "salience": 1.0,
            })
            return mem_id

        def get_context_box(
            self,
            query: str,
            status_filter: str = None,
            limit: int = 3
        ) -> str:
            """Retrieve memories matching query."""
            matching = [
                m for m in self.memories
                if (status_filter is None or m["status"] == status_filter)
            ]
            return "\n".join(m["text"] for m in matching[:limit])

        def get_by_status(self, status: str) -> Dict[str, List]:
            """Get all memories with a given status."""
            matching = [m for m in self.memories if m["status"] == status]
            if not matching:
                return {"ids": [], "documents": [], "metadatas": []}
            return {
                "ids": [m["id"] for m in matching],
                "documents": [m["text"] for m in matching],
                "metadatas": [{"source": m.get("source", "")} for m in matching],
            }

        def update_metadata(self, mem_id: str, status: str, note: str) -> None:
            """Update a memory's status."""
            for m in self.memories:
                if m["id"] == mem_id:
                    m["status"] = status
                    m["note"] = note
                    break

    return InMemoryVessel()


# ==================================================================================
# State Fixtures
# ==================================================================================

@pytest.fixture
def mock_state():
    """Mock state manager."""
    mock = Mock()
    mock.load_project = Mock(return_value={
        "title": "Test Project",
        "goal": "Test goal",
        "progress": 0,
    })
    mock.get_ego = Mock(return_value="Test Ego Profile")
    mock.save_project = Mock(return_value=None)
    return mock


# ==================================================================================
# Configuration Fixtures
# ==================================================================================

@pytest.fixture
def test_config(temp_workspace, monkeypatch):
    """
    Create a test configuration that points to temporary directories.

    Monkeypatches CONFIG to use test paths.
    """
    from config import CONFIG, AstraConfig

    # Create config override
    test_cfg = AstraConfig()
    test_cfg.project.workspace = str(temp_workspace)
    test_cfg.project.tools_dir = str(temp_workspace / "tools")
    test_cfg.project.archives_dir = str(temp_workspace / "archives")

    # Ensure directories exist
    Path(test_cfg.project.tools_dir).mkdir(parents=True, exist_ok=True)
    Path(test_cfg.project.archives_dir).mkdir(parents=True, exist_ok=True)

    return test_cfg


# ==================================================================================
# Helper Fixtures
# ==================================================================================

@pytest.fixture
def capture_logs(caplog):
    """Fixture to capture and assert on log messages."""
    class LogCapture:
        def __init__(self, caplog):
            self.caplog = caplog

        def assert_logged(self, message: str, level: str = "INFO") -> bool:
            """Check if a message was logged at the given level."""
            for record in self.caplog.records:
                if message in record.message and record.levelname == level:
                    return True
            return False

        def get_messages(self) -> List[str]:
            """Get all logged messages."""
            return [r.message for r in self.caplog.records]

    return LogCapture(caplog)


# ==================================================================================
# Markers for Test Organization
# ==================================================================================

def pytest_configure(config):
    """Register custom pytest markers."""
    config.addinivalue_line(
        "markers", "slow: marks tests as slow (deselect with '-m \"not slow\"')"
    )
    config.addinivalue_line(
        "markers", "integration: marks tests as integration tests"
    )
    config.addinivalue_line(
        "markers", "performance: marks tests that measure performance"
    )
