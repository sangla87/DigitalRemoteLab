# Etapa 4: comprobaciones en el servidor (turnos con la Nexys 4 real)

Qué hay ya en el repositorio: planificador de turnos, trabajos por placa, `LabService`, API y página
con turnos, `drl build-idle`. Todo probado con hardware simulado (`pytest`). Falta ver que funciona
con Vivado, la placa y la cámara reales. Con una sola placa no se puede comprobar el reparto entre
varias; eso queda cubierto por los tests con placas simuladas.

Rama de trabajo: `hw/turnos`, creada desde `etapa-4`. Reglas del `CLAUDE.md`: nada de `sudo` sin
confirmar, nunca escribir en la flash, sin números de serie en commits ni PR.

## Preparación

1. `pip install -e ".[dev,camera,web,uart]"` y `pytest`.
2. `drl build-idle` (compila `examples/reposo.vhd` con Vivado). Debe crear `work/idle/<modelo>.bit`.
   Anota cuánto tarda y que no hay avisos nuevos.
3. Para ver los tiempos sin esperar, prueba con `turn_s = 90`, `idle_timeout_s = 30` y
   `queue_timeout_s = 10` en `lab.toml`; al final deja los valores reales.
4. `drl serve` y abre la web desde **dos navegadores distintos** (o uno normal y uno privado: así
   tienen cookies distintas).

## Comprobaciones

| # | Comprobación | Resultado esperado |
|---|---|---|
| a | `drl build-idle` y cargar `work/idle/<modelo>.bit` con `drl program` | Carga y la cámara muestra todos los LED y displays apagados |
| b | Navegador 1: pide turno | Turno inmediato, cuenta atrás, subida y controles activables |
| c | Navegador 2: pide turno | «En cola: posición 1»; ve el vídeo, los controles en solo lectura y los cambios del 1 en directo |
| d | Navegador 1 sube `contador.vhd` y mueve SW0 | Compila, carga y cuenta; el navegador 2 no puede mover nada (mensaje de solo lectura) |
| e | Navegador 1: «Terminar turno» | La placa carga el reposo (LED apagados) **antes** de que el 2 reciba el turno; el 2 pasa a tener el turno y sus controles están a cero y desactivados |
| f | Navegador 2 sube su diseño y no toca nada | Funciona como en (d); el diseño del 1 no se ve en ningún momento después del reposo |
| g | Dejar que acabe el turno por tiempo (`turn_s` corto) | Tras la cuenta atrás se pierde el turno, el panel avisa y la placa vuelve a reposo |
| h | Subir un diseño y terminar el turno **mientras compila** | El resultado se descarta: nunca se programa. El navegador lo indica |
| i | Cerrar la pestaña del navegador con turno y esperar `idle_timeout_s` | Se pierde el turno y la placa vuelve a reposo; el siguiente en cola lo recibe |
| j | Cerrar la pestaña estando en cola | Sale de la cola tras `queue_timeout_s` |
| k | Prórroga: con la cola vacía, «Prorrogar 5 min»; con alguien esperando | La primera suma 5 min una sola vez; con cola, el botón está desactivado |
| l | Quitar `work/idle/<modelo>.bit` y terminar un turno | Aviso en el registro y la placa libre; no se rompe nada |
| m | Mismo comportamiento con la cámara: el vídeo sigue sin cortes durante el cambio de turno | Sin cortes visibles |

## Resultados (10/12/2026, Nexys 4, Vivado 2022.2, cámara Logitech)

Dos Chromium sin interfaz con perfiles (y cookies) distintos, manejados por DevTools: la página
real hace su latido, sus clics, sus subidas y el cierre de pestaña. Durante las pruebas,
`turn_s = 90`, `idle_timeout_s = 30` y `queue_timeout_s = 10`; al terminar, `lab.toml` quedó con
los valores reales (600, 120 y 30). Las líneas de tiempo se tomaron cada 0,15 s de `/api/boards` y
de la cámara (cuenta del contador leída en LED0..3).

**Preparación.** `pytest` correcto. `drl build-idle`: **46,7 s** (Vivado 2022.2, Nexys 4) y crea
`work/idle/nexys4.bit`. Avisos nuevos respecto a un diseño normal, todos esperados en un diseño sin
entradas: Vivado elimina `ctrl_rx` entero (`Synth 8-3332` en sus registros), `Place 30-2953` y un
`timing.rpt` sin rutas (NA). Ningún fallo solo con hardware real: no ha hecho falta cambiar código.

| # | Resultado | Detalle |
|---|---|---|
| a | Correcta | `drl program work/idle/nexys4.bit` en 5,3 s; en la foto solo se ven los LED de alimentación y DONE (LED y displays apagados) |
| b | Correcta | Navegador 1: turno inmediato, cuenta atrás desde 1:30, subida y controles (se activan al cargar el diseño) |
| c | Correcta | Navegador 2: «En cola: posición 1 de 1», vídeo, controles en solo lectura y SW0 del 1 en directo |
| d | Correcta | El 1 sube `contador.vhd` (compila y carga) y SW0 = 1: cuenta a 1 Hz. El panel del 2 está desactivado y una orden forzada por el WebSocket se rechaza («No tienes el turno de esta placa») |
| e | Correcta | «Terminar turno»: a 1,1 s la placa pasa a `resetting` (LED borrados al reconfigurar), carga el reposo y a 6,4 s el 2 recibe el turno, con controles a cero y desactivados |
| f | Correcta | El 2 sube su diseño: durante los 56 s de compilación la placa sigue en reposo (cuenta 0) y luego cuenta a 1 Hz; las órdenes del 1 no tienen efecto |
| g | Correcta | Al llegar a 0:00 se pierde el turno, la página avisa («Tu turno ha terminado…») y la placa carga el reposo y queda libre a los ~5 s |
| h | Correcta | Terminar el turno a los 10 s de compilar: el trabajo acaba en error «El turno ha terminado.» con `program_s` nulo (nunca se programó) |
| i | Correcta | Cerrar la pestaña con turno: a los 30 s la placa pasa a `resetting` y a los 35,4 s el 2 (en cola) recibe el turno |
| j | Correcta | Cerrar la pestaña en cola: sale de la cola a los 10,2 s |
| k | Correcta | Con alguien en cola el botón está desactivado (y la API responde 409). Sin cola: de 0:46 a 5:44, una sola vez; la segunda, «Ya has usado la prórroga de este turno.» |
| l | Correcta | Sin `work/idle/nexys4.bit`: aviso «No hay diseño de reposo…» en el registro, la placa queda libre y se puede volver a pedir turno |
| m | Correcta | Vídeo MJPEG durante un cambio de turno con carga del reposo: 126 fotogramas en 25 s (5 fps), hueco máximo 0,20 s; la página no recarga el vídeo |

Problemas encontrados (en esa rama no se cambió código: no fallan solo con hardware, se reproducen con
los simulados):

- **Una compilación descartada retrasa al siguiente alumno.** Al acabar el turno, Vivado sigue
  compilando hasta el final, y como cada placa tiene un solo hilo de trabajos, el diseño del
  siguiente alumno espera: en (h) su compilación empezó 28 s después de subirlo (82 s en total en
  lugar de ~55). Con el turno de 90 s le quedó muy justo; con 600 s es menos grave, pero cada
  compilación descartada le quita hasta ~50 s. Arreglo posible: matar Vivado al cancelar (como ya
  se hace al superar `compile_timeout_s`).
- **Mensajes viejos en la página.** En (h), tras «Terminar turno» la página vuelve a mostrar
  «Compilando con Vivado…» hasta que Vivado acaba (~40 s) y solo entonces el error. Y al recibir
  un turno nuevo sigue visible «Tu turno ha terminado…» del anterior.
- **Registro.** `drl serve` no configura `logging`: los avisos salen sin nivel ni módulo y los
  `INFO` de turnos («Turno empezado…») no aparecen. Sigue el ruido de «Corrupt JPEG data» de la
  cámara.

## Entrega

Commits pequeños en `hw/turnos`; PR hacia `etapa-4`; informe con la tabla a–m, los problemas
encontrados y sus arreglos, y los tiempos reales de `drl build-idle`.

## Arreglos posteriores (10/12/2026, comprobados con Vivado real el 11/12/2026)

- **Compilación descartada:** al terminar el turno se mata Vivado (grupo de procesos, igual que
  con `compile_timeout_s`), así que el siguiente alumno ya no espera a que acabe. Probado con un
  Vivado simulado; falta ver con el real que el hueco de ~28 s de la comprobación (h) desaparece.
- **Página:** al acabar el turno deja de consultar el trabajo anterior y, al empezar uno nuevo,
  borra el aviso «Tu turno ha terminado».
- **Registro:** `drl serve` configura `logging` (nivel INFO con módulo), así que salen los avisos
  y los mensajes de turnos.

### Comprobación con Vivado real (11/12/2026, Nexys 4, rama `hw/pruebas-fisicas`)

Repetida (h) con `turn_s = 300`, `idle_timeout_s = 30` y `queue_timeout_s = 10`, y dos Chromium
sin interfaz con cookies distintas:

1. El 1 pide turno y el 2 se pone en cola.
2. El 1 sube `contador.vhd` y, a los 10 s de «Compilando con Vivado…», pulsa «Terminar turno».
3. El 2 sube el suyo en cuanto ve «Tienes el turno».

Resultados:

- **Vivado del 1:** `pgrep -f vivado` deja de encontrar sus 3 procesos 0,6 s después de terminar el turno.
- **Compilación del 2:** recibe el turno 5,8 s después (lo que tarda en cargarse el reposo). Su
  compilación empieza 0,3 s después de subirlo; antes esperaba 28 s. Compila en 49 s, carga, y
  aparece «Listo: tu diseño está en la placa».
- **Página del 1 tras terminar:** muestra «Tu turno ha terminado. La placa vuelve a reposo.» y,
  en los 60 s siguientes, no vuelve a aparecer «Compilando con Vivado…».
- **Turno nuevo:** el 1 vuelve a pedir turno y el 2 termina el suyo. Al recibir el turno, el
  aviso «Tu turno ha terminado…» del 1 desaparece (el estado queda vacío). Mientras espera en
  cola, el aviso sigue visible.
- **Registro:** salen «Turno empezado/terminado en la placa nexys1» y los avisos de la UART, con
  nivel y módulo.

Observación: si la página sigue abierta, `drl serve` no termina con SIGTERM, porque uvicorn espera
a que se cierren el vídeo MJPEG y el WebSocket («Waiting for connections to close»). Hubo que
pararlo con SIGKILL.

## Cambio posterior: la prórroga solo en los últimos 3 minutos (11/12/2026)

Para que quien pida turno después no espere hasta 15 min, la prórroga solo se puede pedir cuando
quedan 3 min o menos, una sola vez y sin nadie en cola. Cubierto con tests simulados. Para
comprobarlo con la placa (con `turn_s` corto, p. ej. 90 y `extend_window_s = 30`): el botón
«Prorrogar 5 min» está desactivado al empezar, se activa solo al entrar en la ventana, suma 5 min
y vuelve a desactivarse; con un segundo navegador en cola no se activa.
