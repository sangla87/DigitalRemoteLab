# Etapa 3: interruptores y pulsadores virtuales (diseño propuesto)

Estado: **aprobado** (09/12/2026) e implementado con hardware simulado; la UART está verificada con
la Nexys 4 ([etapa-3-verificacion-uart.md](etapa-3-verificacion-uart.md)) y falta verificar el
conjunto con Vivado, placa y cámara ([etapa-3-verificacion.md](etapa-3-verificacion.md)). El servidor no tiene GPIO, así que
los controles virtuales llegan a la FPGA por la UART del USB de programación (115200 baudios, 8N1).

## Trama

El servidor envía siempre el **estado completo** de los controles, no eventos sueltos: así una
trama perdida o repetida no deja nada desincronizado.

| Byte | Contenido |
|---|---|
| 0 | `0xA5` (sincronismo) |
| 1 | `SW[15:8]` |
| 2 | `SW[7:0]` |
| 3 | bits 0..4: `BTN0..BTN4`; bits 5..6: modo de reloj (`00` 1 kHz, `01` 1 Hz, `10` 10 Hz, `11` manual); bit 7: pulso del reloj manual |
| 4 | XOR de los bytes 1 a 3 |

El receptor ignora las tramas con sincronismo o suma incorrectos y recupera el sincronismo en el
siguiente `0xA5` válido. El bit 7 sustituye al botón físico `BTN0` como pulso: el servidor lo sube y
lo baja en la trama siguiente, y `clock_gen` (que ya detecta flancos) genera un flanco de reloj.

## Cambios previstos

- `hdl/wrapper/ctrl_rx.vhd`: trama → registros de interruptores, botones, modo y pulso (reutiliza
  `uart_rx`). Los registros arrancan a cero tras cargar el `.bit`.
- `drl_top`: los puertos `SW*` y `BTN*` del alumno salen de esos registros; el modo de reloj pasa de
  fijo en compilación a registro (ya no hace falta recompilar para cambiarlo). `BTN0` deja de estar
  reservado en el modo manual.
- `controls.py` (servidor): abre la UART, envía el estado y lo reenvía tras cada carga de un diseño.
  Con `FakeControls` para los tests.
- Web: interruptores y pulsadores en la página, por WebSocket, y botón de pulso para el modo manual.

## Decisiones tomadas

- **Interruptores y botones físicos de la placa: se ignoran.** Nadie está delante y la posición que
  dejó un alumno no debe afectar al siguiente. `drl_top` no tiene puertos `SW`/`BTN`.
- **Un solo propietario de la UART.** Solo el servidor abre el puerto, y las acciones de los
  alumnos pasan siempre por él (con los turnos de la etapa 4).
- **El modo de reloj se elige en ejecución.** El selector de la subida fija solo el modo inicial.
- **La UART permanece abierta** también mientras se programa la FPGA (verificado). Tras cada carga
  el servidor envía el estado inicial, y mientras tanto lo reenvía cada 0,5 s.

## Límites conocidos

- Solo los diseños compilados desde VHDL tienen controles: un `.bit` subido directamente no lleva
  `ctrl_rx`. (Para esos, los interruptores no existen.)
- Una trama dañada o truncada se descarta; si va pegada a otra sin pausa de 1 ms, puede perderse
  también esa. El reenvío periódico lo corrige en menos de un segundo.
- Mientras la FPGA se reconfigura (unos 5 s) no hay respuesta; la UART no se cierra.
- Aún no hay turnos: cualquiera que abra la web puede mover los controles (etapa 4).
