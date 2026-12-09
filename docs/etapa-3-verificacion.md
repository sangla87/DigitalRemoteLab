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

## Entrega

Commits pequeños en `hw/controles`; PR hacia `etapa-3`; informe con una tabla a–l, los problemas
encontrados y sus arreglos, y la política de `uart` en `lab.toml`.
