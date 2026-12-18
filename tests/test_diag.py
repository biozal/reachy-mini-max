"""Diagnostics server: token required, log captured, nap/wake requests reach Max."""
import io
import json
import socket
import time
import urllib.error
import urllib.request
from types import SimpleNamespace

import pytest

from max import diag


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setattr(diag, "TOKEN_FILE", tmp_path / "token")
    body = SimpleNamespace(mic_off=False, _face_seen=0, _yaw=0.0, _pitch=0.0, doa=None)
    bot = SimpleNamespace(body=body, eyes=None, voices=None, state="listening", state_t=time.time(),
                          asleep=False, awake_until=0.0, _nap_request=None, _wake_now=False)
    port = _free_port()
    diag.serve(bot, port)
    return bot, port, diag.token()


def _get(port, path, token=None, method="GET"):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method)
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=3) as r:
        return r.status, r.read()


def test_token_required(server):
    _, port, _ = server
    with pytest.raises(urllib.error.HTTPError) as e:
        _get(port, "/status")
    assert e.value.code == 401
    with pytest.raises(urllib.error.HTTPError):
        _get(port, "/status", token="wrong")


def test_status_frame_and_nap(server):
    bot, port, tok = server
    code, body = _get(port, "/status", tok)
    assert code == 200 and json.loads(body)["state"] == "listening"
    assert _get(port, "/frame.jpg", tok)[0] == 204           # no camera: no picture
    _get(port, "/nap?minutes=5", tok, method="POST")
    assert bot._nap_request == 300
    _get(port, "/wake", tok, method="POST")
    assert bot._wake_now is True


def test_token_file_is_private(server):
    assert oct(diag.TOKEN_FILE.stat().st_mode & 0o777) == "0o600"


def test_log_buffer_keeps_lines():
    buf = diag.LogBuffer(io.StringIO(), 99)
    start = diag.LogBuffer.seq
    buf.write("hello\nwor")
    buf.write("ld\n")
    lines = [l["line"] for l in diag.LogBuffer.since(start)]
    assert lines == ["hello", "world"]
