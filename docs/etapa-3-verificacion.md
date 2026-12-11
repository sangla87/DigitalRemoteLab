# Etapa 3: comprobaciones en el servidor (Vivado, Nexys 4, cámara)

Qué se ha hecho ya en el repositorio: `ctrl_rx.vhd` con su banco de pruebas, `drl_top` con los
controles por UART, `controls.py`, la API y la página. Todo está probado con hardware simulado
(`pytest`, GHDL). Falta ver que funciona con Vivado, la placa y la cámara reales.

Rama de trabajo: `hw/controles`, creada desde `etapa-3`. Reglas del `CLAUDE.md`: nada de `sudo` sin
confirmar, nunca escribir en la flash, sin números de serie en commits ni PR.

## Preparación

1. `pip install -e ".[dev,camera,web,uart]"` y `pytest` (todo debe pasar).
2. En `lab.toml`, en la placa, añade `uart = "/dev/serial/by-id/...-if01-port0"` (la ruta de
   `ls -l /dev/serial/by-id/`; la que termina en `if01`, no `if00`).
3. `drl serve` y abre la web (túnel SSH).

Nota: con `drl compile --program` (sin servidor) los interruptores quedan a 0, porque los de la
placa ya no cuentan y los controles solo existen en la web. Para ver el contador contar hay que
usar la web (comprobaciones b y c).

## Comprobaciones

| # | Comprobación | Resultado esperado |
|---|---|---|
| a | Compilar `examples/contador.vhd` con `drl compile` (y reloj `1khz`) | Compila sin avisos nuevos; revisa `timing.rpt` (sin violaciones de setup/hold) y `utilization.rpt`. Si Vivado se queja de `ctrl_rx`/`uart_rx`, es un fallo que solo sale con Vivado real: arréglalo con un test |
| b | Subir `contador.vhd` desde la web con reloj inicial `1hz` | Compila, carga, y el panel de controles se activa (sin el aviso de «se activan al cargar…») |
| c | Mover SW0 en la web (el contador del ejemplo cuenta con SW0 = 1) | La foto/vídeo muestra el contador contando en los LED0..3 a 1 Hz; con SW0 = 0 se para |
| d | Cambiar el reloj a 10 Hz y a 1 kHz desde el selector, sin recompilar | La cuenta se acelera; a 1 kHz los LED parecen fijos |
| e | Modo manual: el contador no se mueve; cada pulsación de «Pulso de reloj» avanza una cuenta | Un pulso = un paso, sin pasos dobles |
| f | Un diseño con pulsadores (usa `BTN0..BTN4`) y otro con displays (`AN*`, `SEG_*`) | Los pulsadores valen mientras se mantienen; los displays se ven correctamente |
| g | Los interruptores y botones **físicos** de la placa no tienen efecto (pulsa alguno delante de la cámara) | Sin efecto |
| h | Subir un segundo diseño: los controles vuelven a cero y al modo inicial | Estado inicial limpio (SW a 0) |
| i | Subir un `.bit` generado a mano | Se carga, y el panel de controles queda desactivado con su aviso |
| j | Con la web abierta, desconectar y reconectar el USB de la placa (si hay acceso) | El panel indica «sin conexión», y a los pocos segundos vuelve solo y los controles responden (esto cierra el punto (h) de `etapa-3-verificacion-uart.md`) |
| k | Dos navegadores a la vez | Un cambio en uno se ve en el otro |
| l | Tiempo de compilación | Compárala con la de la etapa 2 (no debería cambiar de forma apreciable) |

## Resultados (09/12/2026, Nexys 4, Vivado 2022.2, cámara Logitech)

Hechas con `drl serve` y la API/WebSocket que usa la página (`/api/jobs`, `/ws/controls`), con
fotos de `/api/snapshot` y capturas de la página con Chromium sin interfaz. La cuenta del
contador se leyó en las fotos midiendo el brillo en la posición de cada LED.

**Preparación.** `pytest` correcto (los bancos de pruebas de GHDL se saltan: no está instalado en el
servidor). `uart` añadido a `lab.toml` con la ruta `by-id` que termina en `-if01-port0`.
**Fallo encontrado**: con `drl serve`, uvicorn respondía 404 a `/ws/controls` («No supported
WebSocket library detected») y el panel de controles no se activaba nunca. Arreglado añadiendo
`websockets` al extra `web`; `tests/test_web_server.py` lo reproduce arrancando uvicorn de verdad
(`TestClient` no pasa por uvicorn y no lo detectaba).

| # | Resultado | Detalle |
|---|---|---|
| a | Correcta | Compila en 49 s. Avisos: los mismos que en la etapa 2 (puertos a constante, `Board 49-4`, `CFGBVS`) más `sw_r` recortado de 16 a 1 bit porque el ejemplo solo usa SW0 (esperado). `timing.rpt`: WNS 2,46 ns, WHS 0,18 ns, sin violaciones; `student_clk` ↔ `sys_clk_pin` temporizado y limpio. `UART_TXD_IN` sin `input delay` (entrada asíncrona, sincronizada en `uart_rx`). `utilization.rpt`: 92 LUT y 133 FF |
| b | Correcta | Desde la web con 1 Hz: compila (49 s), carga (5,3 s) y el panel queda activo y conectado, sin el aviso |
| c | Correcta | SW0 = 1: la cuenta avanza 1, 2, 3, 4… a 1 Hz en LED0..3; SW0 = 0: se para (8 fotos iguales en 4 s) |
| d | Correcta | 10 Hz: la cuenta avanza ~2 pasos cada 0,2 s; 1 kHz: LED0..3 encendidos y fijos. Sin recompilar |
| e | Correcta | Manual: sin pulsos la cuenta no cambia (3 s); 12 pulsos = 12 pasos; 5 pulsos seguidos cada 0,2 s y cada 0,1 s = 5 pasos. Sin pasos dobles |
| f | Correcta | Pulsadores: cada BTN0..BTN4 enciende su LED mientras se mantiene y lo apaga al soltar. Displays: los 8 muestran «76543210» (AN0 a la derecha) sin parpadeo a 1 kHz, y SW0 enciende los puntos |
| g | Correcta | Ver «Pruebas con alguien junto a la placa» (11/12/2026): ni los interruptores SW0..SW3 ni los cinco botones físicos tienen efecto. El 09/12 ya se vio con los interruptores físicos SW0, SW2, SW3 y SW7 subidos: la cuenta solo avanzaba con el SW0 virtual |
| h | Correcta | Con SW0, SW15 y BTN2 a 1 y reloj manual, subir otro diseño con 10 Hz: todo a 0, reloj en 10 Hz y ningún LED encendido. Además, 4 recargas de un diseño que recuerda si ha visto SW0 = 1 (con SW0 = 1 antes de la recarga): ninguna vio el estado del diseño anterior |
| i | Correcta | `test_board.bit` hecho a mano: se carga en 5,3 s, el panel queda desactivado con su aviso |
| j | Correcta en parte | Ver «Pruebas con alguien junto a la placa» (11/12/2026): «sin conexión» en 0,6 s y reconexión sola ~1 s después de volver el USB. Pero la FPGA pierde el diseño y la web no se entera |
| k | Correcta | Dos clientes WebSocket: los cambios de uno llegan al otro en ≤ 0,25 s (el intervalo de sondeo del servidor) |
| l | Correcta | Mismo `contador.vhd`, alternando: etapa 2 47,5 s y 47,4 s; etapa 3 48,7 s y 48,7 s (+1,2 s) |

Observaciones (sin cambios en esta rama):

- `POST /api/controls` y `/ws/controls` aceptan órdenes con el panel desactivado: no se envían a
  la placa, pero el estado cambia y la página muestra el interruptor marcado (desactivado) hasta la
  siguiente carga.
- Mientras se programa un diseño nuevo, el hilo de reenvío sigue mandando el estado del anterior
  hasta que `on_programmed` lo pone a cero. En 4 intentos no llegó a verse en la placa (la ventana
  entre el fin de la configuración y el reinicio es muy corta), pero podría evitarse dejando de
  enviar al empezar a programar.
- La cámara llena el log de `drl serve` de «Corrupt JPEG data» (libjpeg); no afecta a las fotos.

**Política de `uart` en `lab.toml`**: en cada placa, la ruta estable
`/dev/serial/by-id/usb-Digilent_Digilent_USB_Device_<serie>-if01-port0` (canal B; nunca la `if00`,
que es el JTAG, ni `/dev/ttyUSBn`, cuyo número cambia según lo conectado). Sin `uart`, `drl serve`
avisa y la página indica que no hay controles virtuales.

## Pruebas con alguien junto a la placa (11/12/2026, Nexys 4, rama `hw/pruebas-fisicas`)

Hechas con `drl serve` (con `uart` en `lab.toml`) y la página real en Chromium sin interfaz. Durante
la prueba se leyeron cada 0,5 s las rutas `by-id`, el aviso del panel de controles y los LED en
`/api/snapshot`.

**(j) Reconexión del USB.** Se subió `contador.vhd` (reloj 1 Hz) desde la web, con SW0 activado:
contaba. Santiago desconectó el USB, esperó ~10 s y lo volvió a conectar.

- **Panel de controles:** 0,6 s después de desconectar, muestra «Sin conexión con la placa: se
  reintenta automáticamente…». En el registro sale el `WARNING` «No se pudo escribir en la UART
  … [Errno 5] Input/output error. Se reintenta en segundo plano.».
- **Rutas `by-id`:** desaparecen las dos y vuelven con **el mismo nombre** (`...-if00-port0` y
  `...-if01-port0`). El número cambió: la UART pasó de `ttyUSB3` a `ttyUSB1`. Por eso hay que
  usar siempre la ruta `by-id`.
- **Reconexión:** el servidor reabre la UART solo, ~1 s después de que vuelva la ruta (unos 11 s
  después de desconectar). Sale «UART de los controles conectada.» y el aviso del panel desaparece.
  No hubo que reiniciar nada.
- **La FPGA pierde el diseño.** La Nexys 4 se alimenta por el USB: al volver solo está encendido
  el LED de alimentación (ni DONE ni los LED del contador). La FPGA queda sin configurar: no
  arranca desde la flash.
  - **Qué ve el alumno:** la página sigue diciendo «Listo: tu diseño está en la placa», con los
    controles activos y conectados, y la placa sigue «ocupada» con su turno. Pero en el vídeo la
    placa está apagada y los controles no hacen nada. Tendría que volver a enviar el diseño (y
    recompilar) sin que nada se lo diga.
  - **Arreglo (11/12/2026, probado con hardware simulado; falta comprobarlo con la placa real):**
    `Controls` avisa cuando la UART vuelve tras una caída, y `LabService` recarga el último `.bit`
    del alumno con turno y lo avisa en el panel. Sin turno no hace nada. Para comprobarlo: repetir
    la desconexión del USB con un turno activo y ver que el contador vuelve solo en unos segundos
    y que el panel dice «se ha vuelto a cargar tu diseño».
  - **Qué debería hacer el servidor (planteamiento original):** tratar la vuelta de la UART tras un fallo como un reinicio
    de la placa.
    - Marcar el diseño cargado como perdido.
    - Si hay un turno activo, volver a cargar el último `.bit` del alumno, que se guarda en
      `work/<trabajo>/drl.bit`, y avisar en la página: «La placa se ha desconectado y se ha vuelto
      a cargar tu diseño».
    - Si no hay turno, cargar el diseño de reposo.
    - Se puede probar con `FakeTransport` haciendo fallar la escritura y luego volver a aceptarla.
      **No está hecho en esta rama.**
- **Cámara:** siguió funcionando todo el tiempo, sin cortes ni reinicios. Al tocar el cable, la
  placa (o la cámara) se movió ~15 px en la imagen.
- **`drl program` tras reconectar:** volver a cargar el `drl.bit` del contador con `drl program`,
  con el servidor en marcha, cargó en 5,3 s. Después los controles de la web responden: con SW0
  cuenta, sin SW0 se para (en 6) y con SW0 vuelve a contar. La `--snapshot` de esa orden falla
  porque la cámara la tiene abierta `drl serve` (es lo esperado, no es por la reconexión).

**(g) Botones e interruptores físicos.** Se cargó desde la web un diseño que lleva SW0..SW3 a
LED0..LED3 y BTN0..BTN4 a LED4..LED8. Desde la web, el SW3 virtual enciende LED3 y lo apaga; con
los controles virtuales a cero, todos los LED están apagados.

- Santiago subió y bajó SW0..SW3 uno a uno y pulsó uno a uno BTNC, BTNU, BTNL, BTNR y BTND
  (sin tocar CPU RESET ni PROG).
- Durante 4 minutos, con la foto cada 0,2 s:
  - LED0..LED8 no se encendieron nunca.
  - El estado de los controles en `/api/controls` no cambió: todo a 0, reloj 1 Hz.
  - El diseño siguió cargado (DONE encendido).
- La única detección fue un destello de 0,3 s en LED15, que el diseño no usa: es un reflejo de la
  mano, no una señal.

## Entrega

Commits pequeños en `hw/controles`; PR hacia `etapa-3`; informe con una tabla a–l, los problemas
encontrados y sus arreglos, y la política de `uart` en `lab.toml`.
