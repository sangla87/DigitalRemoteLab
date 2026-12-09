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

## Entrega

Commits pequeños en `hw/turnos`; PR hacia `etapa-4`; informe con la tabla a–m, los problemas
encontrados y sus arreglos, y los tiempos reales de `drl build-idle`.
