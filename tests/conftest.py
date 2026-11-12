import shutil
import socket
import inspect

import pytest

from src.config import PROJECT_ROOT, Paths, Settings
from src.storage import setup
from tests.fakes import FakeModel


@pytest.fixture(autouse=True)
def forbid_network(request, monkeypatch):
    if request.node.get_closest_marker("live"):
        return
    original_connect = socket.socket.connect
    def denied(sock, address, *args, **kwargs):
        # CPython on Windows implements asyncio's internal socketpair using loopback.
        # Permit only that stdlib IPC path, not provider or application HTTP traffic.
        if isinstance(address,tuple) and address[0] == "127.0.0.1" and any(frame.function == "_fallback_socketpair" for frame in inspect.stack()):
            return original_connect(sock,address,*args,**kwargs)
        raise AssertionError("Ordinary tests must never use the network")
    monkeypatch.setattr(socket.socket,"connect",denied)


@pytest.fixture
def paths(tmp_path):
    for name in ("data","rubrics","exercises"):
        shutil.copytree(PROJECT_ROOT/name,tmp_path/name,ignore=shutil.ignore_patterns("*.db*","__pycache__"))
    result = Paths(tmp_path)
    setup(result)
    return result


@pytest.fixture
def settings():
    return Settings(api_key="offline-test-secret",agent_model="test-agent",judge_model="test-judge",opik_api_key="offline-opik-secret",opik_workspace="test",opik_project="module14-test")


@pytest.fixture
def model():
    return FakeModel()
