import asyncio
import time

import pytest
from test_wrapper import STUDENT

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
pytest.importorskip("multipart")

from fastapi.testclient import TestClient  # noqa: E402

from digitalremotelab.camera import FakeCamera  # noqa: E402
from digitalremotelab.compiler import FakeCompiler  # noqa: E402
from digitalremotelab.config import BoardConfig, LabConfig  # noqa: E402
from digitalremotelab.controls import Controls, FakeTransport  # noqa: E402
from digitalremotelab.lab import Lab  # noqa: E402
from digitalremotelab.programmer import FakeProgrammer  # noqa: E402
from digitalremotelab.scheduler import Scheduler  # noqa: E402
from digitalremotelab.service import LabService  # noqa: E402
from digitalremotelab.stream import CameraStream  # noqa: E402
from digitalremotelab.web.app import BOUNDARY, create_app, mjpeg_parts  # noqa: E402

JPEG = b"\xff\xd8\xff\xe0FAKE\xff\xd9"


def build_service(tmp_path, boards=(("n1", "nexys4"),), controls_kwargs=None, **scheduler_kwargs):
    """Servicio con placas, cámaras y UART simuladas (una `FakeTransport` por placa)."""
    config = LabConfig(
        boards=tuple(BoardConfig(id=i, model=m) for i, m in boards), work_dir=str(tmp_path / "w")
    )
    programmer = FakeProgrammer()
    lab = Lab(config, programmer, lambda b: FakeCamera(JPEG), FakeCompiler(config.work_dir))
    transports = {i: FakeTransport() for i, _ in boards}
    controls = {
        i: Controls(transports[i], keepalive_s=0.05, pulse_s=0.02, **(controls_kwargs or {}))
        for i, _ in boards
    }
    streams = {i: CameraStream(FakeCamera(JPEG), fps=50) for i, _ in boards}
    service = LabService(lab, streams, controls)
    if scheduler_kwargs:
        service.scheduler = Scheduler(
            [(i, m) for i, m in boards],
            on_start=service._turn_started,
            on_end=service._turn_ended,
            **scheduler_kwargs,
        )
    service.programmer = programmer
    service.transports = transports
    return service


def take_turn(client, model="nexys4"):
    res = client.post("/api/turn", json={"model": model})
    assert res.status_code == 200, res.text
    return res.json()


@pytest.fixture
def client(tmp_path):
    service = build_service(tmp_path)
    with TestClient(create_app(service)) as c:
        c.programmer = service.programmer
        c.service = service
        take_turn(c)
        yield c


def wait_job(client, job_id, timeout=10):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["state"] in ("done", "error"):
            return job
        time.sleep(0.02)
    raise AssertionError("trabajo sin terminar")


def upload(client, name, data, **form):
    return client.post("/api/jobs", files={"file": (name, data)}, data=form)


def test_index_and_config(client):
    page = client.get("/")
    assert page.status_code == 200 and "Laboratorio remoto" in page.text
    cfg = client.get("/api/config").json()
    assert cfg["boards"] == [{"id": "n1", "model": "nexys4", "name": "Digilent Nexys 4"}]
    assert cfg["models"] == [{"id": "nexys4", "name": "Digilent Nexys 4"}]
    assert set(cfg["clocks"]) == {"1khz", "1hz", "10hz", "manual"}


def test_upload_vhdl_runs_the_whole_flow(client):
    res = upload(client, "contador.vhd", STUDENT, clock="1khz")
    assert res.status_code == 202
    job = wait_job(client, res.json()["id"])
    assert job["state"] == "done" and job["clock"] == "1khz"
    assert len(client.programmer.programmed) == 1


def test_invalid_vhdl_gets_all_the_problems(client):
    bad = STUDENT.replace("LED1", "LEDX").replace("SEG_A", "SEGX")
    res = upload(client, "x.vhdl", bad)
    assert res.status_code == 422
    text = " ".join(res.json()["errors"])
    assert "LEDX" in text and "SEGX" in text


def test_upload_bitstream(client, make_bit):
    data = make_bit(part="7a100tcsg324").read_bytes()
    res = upload(client, "d.bit", data)
    assert res.status_code == 202
    assert wait_job(client, res.json()["id"])["state"] == "done"
    wrong = make_bit(part="7z010clg400", name="z.bit").read_bytes()
    res = upload(client, "z.bit", wrong)
    assert res.status_code == 422 and "7z010" in " ".join(res.json()["errors"])


def test_rejects_other_extensions_non_utf8_and_oversize(client):
    assert upload(client, "virus.exe", b"x").status_code == 415
    assert upload(client, "a.vhd", b"\xff\xfe\xfa").status_code == 422
    assert upload(client, "a.vhd", b"x" * (5 * 1024 * 1024)).status_code == 413


def test_unknown_clock_and_unknown_job(client):
    res = upload(client, "a.vhd", STUDENT, clock="2hz")
    assert res.status_code == 422 and "reloj" in " ".join(res.json()["errors"])
    assert client.get("/api/jobs/nada").status_code == 404


def test_snapshot_returns_the_latest_frame(client):
    end = time.monotonic() + 5
    while time.monotonic() < end:
        res = client.get("/api/snapshot")
        if res.status_code == 200:
            break
        time.sleep(0.02)
    assert res.status_code == 200 and res.content == JPEG
    assert res.headers["content-type"] == "image/jpeg"


def test_mjpeg_parts_have_boundary_and_length():
    stream = CameraStream(FakeCamera(JPEG), fps=100)
    stream.start()

    async def collect():
        return [part async for part in mjpeg_parts(stream, fps=100, max_frames=2)]

    try:
        parts = asyncio.run(asyncio.wait_for(collect(), 5))
    finally:
        stream.stop()
    assert len(parts) == 2
    for part in parts:
        assert part.startswith(f"--{BOUNDARY}\r\nContent-Type: image/jpeg\r\n".encode())
        assert f"Content-Length: {len(JPEG)}".encode() in part and JPEG in part


def test_stream_survives_camera_errors_and_recovers():
    from digitalremotelab.camera import CameraError

    class Flaky:
        def __init__(self):
            self.calls = 0

        def capture_jpeg(self):
            self.calls += 1
            if self.calls < 3:
                raise CameraError("sin cámara")
            return JPEG

    stream = CameraStream(Flaky(), fps=100, retry_s=0.01)
    stream.start()
    try:
        end = time.monotonic() + 5
        while stream.latest()[1] is None and time.monotonic() < end:
            time.sleep(0.01)
        assert stream.latest()[1] == JPEG and stream.error is None
    finally:
        stream.stop()


# --- Controles virtuales -------------------------------------------------------------------


@pytest.fixture
def ctl_client(tmp_path):
    service = build_service(tmp_path)
    with TestClient(create_app(service)) as c:
        c.transport = service.transports["n1"]
        take_turn(c)
        yield c


def test_controls_are_disabled_until_a_vhdl_design_is_programmed(ctl_client):
    state = ctl_client.get("/api/controls").json()
    assert state["available"] and state["enabled"] is False
    res = upload(ctl_client, "contador.vhd", STUDENT, clock="manual")
    wait_job(ctl_client, res.json()["id"])
    state = ctl_client.get("/api/controls").json()
    assert state["enabled"] is True and state["clock"] == "manual"
    assert ctl_client.transport.frames  # se envió el estado inicial tras cargar


def test_bitstream_upload_does_not_enable_controls(ctl_client, make_bit):
    res = upload(ctl_client, "a.bit", make_bit(part="7a100tcsg324").read_bytes())
    assert wait_job(ctl_client, res.json()["id"])["state"] == "done"
    assert ctl_client.get("/api/controls").json()["enabled"] is False


def test_rest_commands(ctl_client):
    wait_job(ctl_client, upload(ctl_client, "c.vhd", STUDENT).json()["id"])
    assert ctl_client.post("/api/controls", json={"switch": [2, True]}).json()["switches"][2]
    assert ctl_client.post("/api/controls", json={"button": [0, True]}).json()["buttons"][0]
    assert ctl_client.post("/api/controls", json={"clock": "10hz"}).json()["clock"] == "10hz"
    assert ctl_client.transport.frames[-1][3] >> 5 & 3 == 2
    for bad in ({"switch": [99, True]}, {"switch": [1, 1]}, {"clock": 5}, {"x": 1}, {}, [1]):
        res = ctl_client.post("/api/controls", json=bad)
        assert res.status_code == 422, bad
        assert res.json()["errors"]


def test_websocket_sends_state_applies_commands_and_reports_errors(ctl_client):
    wait_job(ctl_client, upload(ctl_client, "c.vhd", STUDENT).json()["id"])
    with ctl_client.websocket_connect("/ws/controls") as ws:
        assert ws.receive_json()["enabled"] is True
        ws.send_json({"switch": [4, True]})
        state = ws.receive_json()
        assert state["switches"][4] is True
        ws.send_json({"switch": [40, True]})
        assert "no existe" in ws.receive_json()["error"]
        ws.send_text("no es json")
        assert "inválida" in ws.receive_json()["error"]
        ws.send_json({"pulse": True})
        assert any(m.get("pulse") for m in (ws.receive_json(), ws.receive_json()))


def test_a_change_from_one_client_reaches_the_others(ctl_client):
    wait_job(ctl_client, upload(ctl_client, "c.vhd", STUDENT).json()["id"])
    with ctl_client.websocket_connect("/ws/controls") as ws:
        ws.receive_json()
        ctl_client.post("/api/controls", json={"switch": [9, True]})
        assert ws.receive_json()["switches"][9] is True
