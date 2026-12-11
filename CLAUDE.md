# DigitalRemoteLab: instrucciones para Claude Code

Laboratorio remoto de FPGAs Digilent (Nexys 4, Nexys 4 DDR, Zybo Z7-10) para una asignatura de
electrónica digital de la URJC. Los alumnos diseñan con [Digital](https://github.com/hneemann/Digital),
exportan VHDL y probarán sus circuitos en una placa real vista por cámara. Trabaja en español.

## Estado

Ver el README ("Estado del proyecto"). Etapa 1 (cargar un `.bit` y fotografiar la placa, sin web)
hecha y verificada con una Nexys 4 real (17/11/2026). Etapa 2 (compilar el VHDL de Digital con
Vivado y web con vídeo): escrita según `docs/etapa-2-diseno.md` y verificada con Vivado, placa y
cámara reales (09/12/2026, `docs/etapa-2-verificacion.md`); quedan decisiones de despliegue.

Etapa 3 (controles virtuales por UART) en la rama `etapa-3`: diseño aprobado
(`docs/etapa-3-diseno.md`), UART comprobada con la Nexys 4 (`docs/etapa-3-verificacion-uart.md`:
canal B `if01` = UART, canal A `if00` = JTAG, a la vez) y código verificado con Vivado, placa y
cámara reales (09/12/2026, `docs/etapa-3-verificacion.md`); reconexión del USB y botones físicos
comprobados el 11/12/2026. Al reconectar el USB la FPGA pierde el diseño: el servidor ya recarga el
último del alumno con turno (escrito con hardware simulado, falta comprobarlo con la placa).

Etapa 4 (turnos, sesiones y varias placas) en la rama `etapa-4`: diseño en `docs/etapa-4-diseno.md`,
verificada con Vivado, la Nexys 4 y la cámara (10/12/2026, `docs/etapa-4-verificacion.md`); el
reparto entre varias placas solo se ha probado con placas simuladas.

## Comandos

```bash
pip install -e ".[dev,camera]"
pytest                       # tests con hardware simulado (deben pasar siempre)
ruff check . && ruff format .
drl doctor | drl devices | drl boards | drl info X.bit | drl program X.bit --snapshot f.jpg
```

## Mapa del código (`src/digitalremotelab/`)

- `boards.py`: catálogo de modelos de placa (nombre en openFPGALoader, FPGA esperada).
- `config.py`: `lab.toml`; cada placa tiene `model`, número de serie del FTDI y cámara.
- `bitstream.py`: valida la cabecera de un `.bit` y que la FPGA coincide con la de la placa.
- `programmer.py`: ejecuta `openFPGALoader` (`Programmer`); `FakeProgrammer` para tests.
- `camera.py`: captura JPEG con OpenCV (`Camera`); `FakeCamera` para tests.
- `usb.py`: lista placas FTDI (con su serie) y cámaras leyendo sysfs.
- `lab.py`: fachada que usarán la CLI y el futuro backend web.
- `portcheck.py`: valida el VHDL de Digital (entidad `main`, puertos permitidos, librerías).
- `pins.py`: pines por placa de los puertos del alumno (verificados contra los XDC maestros de Digilent).
- `wrapper.py`: genera `drl_top.vhd` y el XDC para un diseño validado.
- `compiler.py`: `VivadoCompiler` (batch, un directorio por compilación, tiempo máximo) y `FakeCompiler`.
- `controls.py`: controles virtuales (estado, trama por UART, `SerialTransport`/`FakeTransport`).
- `scheduler.py`: turnos (cola por modelo, turno exclusivo por placa). `service.py`: `LabService`, une
  placas, cámaras, controles, trabajos y turnos; carga el diseño de reposo al acabar cada turno.
- `jobs.py`: trabajos (un hilo por placa; valida al enviar, compila, carga; con dueño y cerradura por placa). `stream.py`: último fotograma de la cámara para el vídeo.
- `web/`: app FastAPI (`create_app`), página estática; `drl serve` la arranca.
- `hdl/uart/`: `uart_rx.vhd`, `uart_tx.vhd` (115200 8N1) y su testbench. `hdl/uart_test/`: diseño de eco para la placa.
- `hdl/wrapper/`: `clock_gen.vhd` (reloj 1 kHz / 1 Hz / 10 Hz / manual), `ctrl_rx.vhd` (tramas UART →
  controles) y sus testbenches GHDL. Con `hdl/uart/uart_rx.vhd` acompañan siempre al diseño.
- `hdl/test_board/`: diseño de prueba (VHDL, XDC por placa) y `scripts/build_test_bitstream.tcl`.

## Reglas

- **Hardware siempre detrás de interfaces** con versión simulada. Si un fallo aparece solo con
  hardware real, arréglalo y añade un test que lo reproduzca con los simulados.
- **Solo SRAM.** Carga con `openFPGALoader -m`. No escribas nunca en la flash de la placa (`-f`) ni
  la borres. Una placa de un alumno nunca debe quedar con un diseño persistente.
- **No toques el sistema más allá de lo que pide `docs/etapa-1-verificacion.md`** (paquetes, regla
  udev, grupos). Pide confirmación antes de cualquier otro `sudo`.
- **Vivado** está en `/tools/Xilinx/Vivado/2022.2` (`source .../settings64.sh`). Se ejecuta siempre
  en modo batch y con un directorio de trabajo propio (`build/`).
- **No subas a git** `lab.toml`, ficheros `.bit`, fotos ni nada de `build/` (ya están en
  `.gitignore`). Nunca pegues credenciales ni números de serie reales en commits o issues.
- La Nexys 4 y la Nexys 4 DDR tienen **pines distintos**: no mezcles sus `.xdc`. Los pines de
  `hdl/test_board/*.xdc` proceden de los XDC oficiales de Digilent; si añades otros, verifícalos
  contra el XDC maestro de Digilent y no los escribas de memoria.
- Documenta en el README lo que quede hecho y lo pendiente, en español.

## Flujo de ramas

- La etapa vigente vive en una rama `etapa-N` con su pull request.
- Los arreglos hechos desde el servidor con hardware real van en una rama `hw/<tema>` creada desde
  la etapa vigente, con commits pequeños, y se abre un pull request hacia `etapa-N`.
- No hagas push directo a `main` ni a `etapa-N` si no te lo piden: dos sesiones editando la misma
  rama a la vez generan conflictos.
