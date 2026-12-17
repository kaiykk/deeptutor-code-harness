"""Verify the loopback launcher without binding ports or spawning services."""

from unittest.mock import MagicMock, Mock

import pytest

from scripts import dev_web


@pytest.mark.parametrize("flags", [[], ["--production"]], ids=["dev", "production"])
def test_uvicorn_keep_alive(monkeypatch, tmp_path, flags):
    monkeypatch.setattr(dev_web.sys, "argv", ["dev_web.py", *flags])
    monkeypatch.setattr(dev_web, "HOME", tmp_path)
    monkeypatch.setattr(dev_web.socket, "socket", MagicMock())
    monkeypatch.setattr(dev_web.signal, "signal", Mock())
    monkeypatch.setattr(dev_web.os, "killpg", Mock())
    child = Mock(returncode=0)
    child.poll.return_value = 0
    launch = Mock(return_value=child)
    monkeypatch.setattr(dev_web.subprocess, "Popen", launch)

    assert dev_web.main() == 0
    api, web = (call.args[0] for call in launch.call_args_list)
    assert api[1:4] == ["-m", "uvicorn", "adapters.deeptutor.app:app"]
    assert api.count("--timeout-keep-alive") == 1
    assert api[api.index("--timeout-keep-alive") + 1] == "75"
    assert "--timeout-keep-alive" not in web
