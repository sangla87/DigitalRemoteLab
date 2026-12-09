#!/usr/bin/env python3
"""Comprobación de la UART del USB de programación con el diseño `uart_test` (eco).

    python scripts/uart_probe.py --list
    python scripts/uart_probe.py /dev/serial/by-id/...-if01-port0
    python scripts/uart_probe.py PUERTO --during "drl program build/nexys4/uart_test.bit"

Con `--during`, el puerto permanece ABIERTO mientras se ejecuta la orden (que usa el canal JTAG de
la misma placa): demuestra que el canal B (UART) y el A (JTAG) pueden usarse a la vez. Necesita
pyserial: pip install 'digitalremotelab[uart]'.
"""

from __future__ import annotations

import argparse
import glob
import shlex
import subprocess
import sys
import time

TEST_BYTES = (0x55, 0xA5, 0x00, 0xFF, 0x3C, 0x01, 0x80)


def list_ports() -> int:
    found = sorted(glob.glob("/dev/serial/by-id/*")) + sorted(glob.glob("/dev/ttyUSB*"))
    print("Puertos serie (use la ruta /dev/serial/by-id/...: es estable entre reinicios):")
    for path in found or ["(ninguno)"]:
        print(f"  {path}")
    return 0


def echo_round(ser, label: str, timeout_s: float = 0.5) -> bool:
    ser.reset_input_buffer()
    bad = 0
    for value in TEST_BYTES:
        ser.write(bytes([value]))
        ser.flush()
        got = ser.read(1)
        if got != bytes([value]):
            bad += 1
            print(f"  {label}: enviado 0x{value:02X}, recibido {got.hex() or 'nada'}")
    ok = bad == 0
    status = "OK" if ok else "FALLO"
    print(f"[{status}] {label}: {len(TEST_BYTES) - bad}/{len(TEST_BYTES)} bytes con eco")
    return ok


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("port", nargs="?")
    parser.add_argument("--list", action="store_true", help="Lista los puertos serie y sale.")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--during", metavar="ORDEN", help="Orden a ejecutar con el puerto abierto.")
    args = parser.parse_args()

    if args.list:
        return list_ports()
    if not args.port:
        parser.error("indica el puerto (o usa --list)")
    try:
        import serial
    except ImportError:
        print("Falta pyserial: pip install 'digitalremotelab[uart]'", file=sys.stderr)
        return 2

    try:
        # serial_for_url: igual que Serial con una ruta, y acepta loop:// (eco simulado, tests).
        ser = serial.serial_for_url(args.port, args.baud, timeout=0.5)
    except (serial.SerialException, OSError) as exc:
        print(f"No se pudo abrir {args.port}: {exc}", file=sys.stderr)
        print(
            "¿Permisos? Mira `ls -l` del puerto (grupo dialout) antes de cambiar nada.",
            file=sys.stderr,
        )
        return 2
    results = []
    with ser:
        results.append(echo_round(ser, "antes"))
        if args.during:
            print(f"Ejecutando con el puerto abierto: {args.during}")
            # Sin esto, con la salida en una tubería, lo impreso hasta aquí aparecía después de la
            # salida de la orden y parecía que la carga había ocurrido antes del primer eco.
            sys.stdout.flush()
            started = time.monotonic()
            proc = subprocess.run(shlex.split(args.during), check=False)
            elapsed = time.monotonic() - started
            print(f"  orden terminada con código {proc.returncode} en {elapsed:.1f} s")
            results.append(proc.returncode == 0)
            time.sleep(1.0)
            ser.reset_input_buffer()
            results.append(echo_round(ser, "después (mismo puerto, sin reabrir)"))
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
