# Etapa 3, paso previo: la UART del USB de programación en el servidor

Antes de escribir los controles virtuales hay que confirmar con hardware real que el canal B del
FT2232 (la UART) se puede usar **a la vez** que `openFPGALoader` usa el canal A (JTAG), y que el
receptor UART funciona en la placa. Se hace en el servidor, en una rama `hw/uart` creada desde
`etapa-3`, con commits pequeños (ver [trabajar-con-claude-code.md](trabajar-con-claude-code.md)).

Los pines están ya verificados contra los XDC maestros de Digilent y son los mismos en la Nexys 4 y
la Nexys 4 DDR: `UART_TXD_IN` = **C4** (entrada de la FPGA; es la línea que el PC transmite) y
`UART_RXD_OUT` = **D4** (salida de la FPGA; es la que el PC recibe). La simulación (GHDL) del
receptor y el transmisor ya pasa; esta lista comprueba lo que la simulación no puede.

## Preparación

```bash
git fetch origin && git checkout etapa-3 && git pull && git checkout -b hw/uart
source .venv/bin/activate
pip install -e ".[uart,web,camera,dev]" && pytest -q
source /tools/Xilinx/Vivado/2022.2/settings64.sh
vivado -mode batch -nojournal -nolog -source scripts/build_uart_test.tcl -tclargs nexys4
drl info build/nexys4/uart_test.bit        # válido para 7a100t
drl program build/nexys4/uart_test.bit     # solo SRAM, como siempre
```

Si `drl serve` está en marcha, páralo: tiene la cámara abierta y `drl snapshot` falla.

## Comprobaciones

| # | Prueba | Resultado esperado |
|---|---|---|
| a | `python scripts/uart_probe.py --list` y `ls -l /dev/serial/by-id/` | Aparecen los canales del FT2232 (JTAG = `if00`, UART = `if01`, o la numeración que haya). Anota cuál es la UART y la ruta `by-id` (es la que se usará en `lab.toml`; **no** pegues el número de serie en commits ni en el PR). |
| b | `ls -l` del puerto de la UART y `groups` | Si el usuario no puede abrirlo (grupo `dialout`), **no cambies nada sin preguntarme**: anota el problema y la orden que propones. |
| c | `python scripts/uart_probe.py <ruta by-id de la UART>` | `[OK] antes: 7/7 bytes con eco`. Los LED[7:0] muestran el último byte (0x80) y LED[15:8] el contador (0x07): compruébalo con `drl snapshot -o uart.jpg`. |
| d | `python scripts/uart_probe.py <puerto> --during "drl program build/nexys4/uart_test.bit"` | Tres `[OK]`: eco antes, orden terminada con código 0 con el puerto abierto, y eco después **sin reabrir** el puerto. Es la prueba clave: UART y JTAG a la vez. |
| e | Igual con `--during "openFPGALoader -b nexys_a7_100 --detect"` | Detecta la FPGA y el puerto sigue sirviendo. |
| f | Repite (c) 100 veces: `for i in $(seq 100); do python scripts/uart_probe.py <puerto> \|\| break; done` | Ningún fallo (baudios a 115200 con 100 MHz: 868 ciclos por bit). |
| g | Mientras otra terminal envía bytes en bucle al puerto, ejecuta `drl program ...` | La carga termina bien y el puerto no se queda bloqueado. Si puedes leer `dmesg` sin `sudo`, revisa que no haya errores del USB. |
| h | Desconecta y reconecta el USB de la placa (o apaga y enciende) y repite (a) y (c) | La ruta `by-id` es la misma y el puerto vuelve a funcionar. |

### Resultados (09/12/2026, Nexys 4)

Correctas a–g. (h), reconectar el USB, se hizo el 11/12/2026: ver más abajo.

- Canales: `...-if00-port0` → `ttyUSB0` es el **JTAG** (canal A: `openFPGALoader` le quita el
  driver serie mientras programa y el kernel lo vuelve a crear después) y
  `/dev/serial/by-id/usb-Digilent_Digilent_USB_Device_...-if01-port0` → `ttyUSB3` es la **UART**
  (canal B). El número `ttyUSBn` depende de lo que haya conectado: usa siempre la ruta `by-id`.
- No escribas en `if00`: en modo serie sus líneas son las del JTAG.
- Permisos: `root:dialout 660` y el usuario ya está en `dialout`; no hubo que cambiar nada.
- (d) y (g): la UART sigue abierta durante la carga; mientras la FPGA se reconfigura (unos 5 s) no
  hay eco y vuelve solo, sin reabrir el puerto ni errores de escritura.
- `dmesg` y `journalctl -k` no se pueden leer sin privilegios en el servidor (`dmesg_restrict`).

### (h) Reconexión del USB (11/12/2026, Nexys 4)

Correcta. Con `drl serve` en marcha y la UART abierta, se desconectó el USB ~10 s y se volvió a
conectar:

- Las dos rutas `by-id` desaparecen y vuelven con el mismo nombre (`...-if00-port0` y
  `...-if01-port0`).
- El número cambia: la UART pasó de `ttyUSB3` a `ttyUSB1`, y el JTAG sigue en `ttyUSB0`.
- El servidor reabre la UART solo, ~1 s después de que vuelva la ruta, y los controles vuelven a
  llegar a la placa.
- (a) y (c) se repitieron en la práctica a través de la web: los controles virtuales mueven el
  contador por esa UART.
- La FPGA pierde el diseño al quedarse sin alimentación: ver (j) en `etapa-3-verificacion.md`.

## Qué entregar

- Rama `hw/uart` con el PR hacia `etapa-3` (solo con cambios necesarios: ajustes del script,
  de la documentación o, si hiciera falta, de la regla udev **tras mi confirmación**).
- Una tabla con el resultado de a–h, la ruta `by-id` sin número de serie (usa `...`) y la numeración
  que aparece (`ttyUSB0/1` y cuál es JTAG y cuál UART).
- Si (d) falla, el mensaje exacto y qué proceso tenía el puerto o el canal ocupado: ese resultado
  decide el diseño de la etapa 3 (por ejemplo, que el servidor abra la UART solo tras programar).
