"""scripts/uart_probe.py con un puerto simulado: `loop://` de pyserial devuelve lo que se escribe,
como el diseño de eco `uart_test`."""

import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("serial")

PROBE = Path(__file__).resolve().parent.parent / "scripts" / "uart_probe.py"


def run_probe(*args: str) -> subprocess.CompletedProcess:
    # stdout a una tubería, no a una terminal: así se ejecuta en el servidor con `| tee` o desde
    # Claude Code, y es cuando Python acumula los print en un búfer.
    return subprocess.run(
        [sys.executable, str(PROBE), *args], capture_output=True, text=True, timeout=30
    )


def test_echo_with_simulated_port():
    proc = run_probe("loop://")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "[OK] antes: 7/7 bytes con eco" in proc.stdout


def test_during_output_keeps_chronological_order():
    """Con la placa real, la salida de `drl program` aparecía antes que «[OK] antes» porque los
    print del script seguían en el búfer cuando la orden hija escribía."""
    child = f"{sys.executable} -c \"print('SALIDA DE LA ORDEN')\""
    proc = run_probe("loop://", "--during", child)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    out = proc.stdout
    before = out.index("[OK] antes")
    running = out.index("Ejecutando con el puerto abierto")
    child_out = out.index("SALIDA DE LA ORDEN")
    after = out.index("[OK] después (mismo puerto, sin reabrir)")
    assert before < running < child_out < after


def test_failing_command_is_reported():
    child = f'{sys.executable} -c "raise SystemExit(3)"'
    proc = run_probe("loop://", "--during", child)
    assert proc.returncode == 1
    assert "orden terminada con código 3" in proc.stdout
