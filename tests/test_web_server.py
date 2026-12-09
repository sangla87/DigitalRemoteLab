"""La web servida por uvicorn de verdad (no por `TestClient`), con hardware simulado.

`TestClient` habla con la app directamente y no necesita la biblioteca de WebSocket de uvicorn.
Con `drl serve` en el servidor, sin `websockets` ni `wsproto` instalados, uvicorn respondía 404 a
`/ws/controls` y los controles de la página no llegaban a activarse (verificado con la Nexys 4).
"""

import base64
import os
import socket
import threading
import time

import pytest

pytest.importorskip("fastapi")
uvicorn = pytest.importorskip("uvicorn")

from digitalremotelab.camera import FakeCamera  # noqa: E402
from digitalremotelab.compiler import FakeCompiler  # noqa: E402
from digitalremotelab.config import BoardConfig, LabConfig  # noqa: E402
from digitalremotelab.controls import Controls, FakeTransport  # noqa: E402
from digitalremotelab.lab import Lab  # noqa: E402
from digitalremotelab.programmer import FakeProgrammer  # noqa: E402
from digitalremotelab.service import LabService  # noqa: E402
from digitalremotelab.stream import CameraStream  # noqa: E402
from digitalremotelab.web.app import create_app  # noqa: E402

JPEG = b"\xff\xd8\xff\xe0FAKE\xff\xd9"


@pytest.fixture
def server(tmp_path):
    config = LabConfig(boards=(BoardConfig(id="n1", model="nexys4"),), work_dir=str(tmp_path / "w"))
    lab = Lab(config, FakeProgrammer(), lambda b: FakeCamera(JPEG), FakeCompiler(config.work_dir))
    stream = CameraStream(FakeCamera(JPEG), fps=20)
    app = create_app(LabService(lab, {"n1": stream}, {"n1": Controls(FakeTransport())}))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    # Mismos parámetros que `drl serve` (cli.py): sin elegir implementación de WebSocket.
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    end = time.monotonic() + 10
    while not srv.started:
        assert time.monotonic() < end, "uvicorn no arrancó"
        time.sleep(0.02)
    yield port
    srv.should_exit = True
    thread.join(timeout=10)


def test_websocket_upgrade_works_with_the_real_server(server):
    key = base64.b64encode(os.urandom(16)).decode()
    request = (
        "GET /ws/controls HTTP/1.1\r\n"
        f"Host: 127.0.0.1:{server}\r\n"
        "Upgrade: websocket\r\nConnection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
    )
    with socket.create_connection(("127.0.0.1", server), timeout=5) as conn:
        conn.sendall(request.encode())
        status = conn.recv(4096).split(b"\r\n", 1)[0]
    assert b" 101 " in status, f"uvicorn no acepta WebSocket ({status!r}): falta la biblioteca"
