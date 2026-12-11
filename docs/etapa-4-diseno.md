# Etapa 4: turnos, sesiones y varias placas

Estado: **decisiones aprobadas** (09/12/2026); implementado y verificado con la Nexys 4, Vivado y
la cámara ([etapa-4-verificacion.md](etapa-4-verificacion.md)); varias placas, solo con placas
simuladas.

## Decisiones

- **Turno exclusivo por placa.** Quien tiene el turno sube diseños, recompila y mueve los controles.
  El resto solo ve el vídeo, el estado de los controles (solo lectura) y su posición en la cola.
- **Duración:** 10 min. Una única prórroga de 5 min, que solo se puede pedir en los **últimos 3
  minutos** del turno y si nadie espera ese modelo (así quien llega después espera como mucho 8
  min, no 15: sin esa ventana, el primero podría pedirla nada más empezar).
- **Varias placas, repartidas por modelo.** El alumno pide un modelo (Nexys 4, Nexys 4 DDR…); hay una
  cola por modelo y recibe la primera placa libre de ese modelo. Todo se prueba con placas
  simuladas; el laboratorio real tiene hoy una Nexys 4.
- **Identidad:** hasta la etapa 5 (LTI desde el aula virtual), cada navegador es un alumno anónimo
  con una cookie de sesión (`drl_session`, aleatoria, `HttpOnly`, `SameSite=Lax`). La función que
  identifica al usuario es un único punto (`identify`), que la etapa 5 sustituirá.

## Reglas del planificador (`scheduler.py`)

- Una sesión solo puede estar en una cola o tener un turno a la vez. Pedir turno de nuevo es
  idempotente.
- Si hay una placa libre del modelo y nadie espera, el turno empieza al momento.
- La web consulta su estado cada 2 s: esa consulta es el «latido». Una sesión en cola sin latido
  durante 30 s sale de la cola; con turno y sin latido durante 120 s, pierde el turno.
- Al terminar el turno (tiempo, abandono, inactividad o el propio alumno), la placa pasa a
  «reiniciando», se cancela lo que quedara pendiente de esa sesión, se desactivan los controles y se
  carga el diseño de reposo (todo apagado); solo entonces se entrega al siguiente de la cola.
- Máximo 30 en cola por modelo.

## Qué pasa con los trabajos

- Subir un diseño exige tener turno y va siempre a la placa del turno (el campo `board` se ignora).
- Un alumno solo puede tener un trabajo en curso a la vez.
- Los trabajos son de su sesión: otra sesión no puede consultarlos.
- Si el turno acaba mientras compila, el resultado se descarta: **nunca se programa un diseño en
  una placa que ya no es de su dueño.** Una cerradura por placa impide que una carga y el reinicio
  coincidan.
- Vivado es pesado: las compilaciones simultáneas están limitadas (`compile_slots`, 2 por defecto).

## Diseño de reposo

La placa se deja con un diseño sin nada encendido (nunca se escribe en la flash). Se compila con el
mismo flujo ya verificado: `drl build-idle` compila `examples/reposo.vhd` para cada modelo y guarda
`work/idle/<modelo>.bit`. Sin él el reinicio solo desactiva los controles y lo avisa en el registro.

## API

| Método | Ruta | Para qué |
|---|---|---|
| GET | `/api/turn` | estado de mi turno (y latido): `none`, `waiting` (posición) o `active` (placa, segundos restantes, si puedo prorrogar) |
| POST | `/api/turn` `{"model": "nexys4"}` | pedir turno |
| POST | `/api/turn/extend` | prórroga (solo en los últimos 3 min y sin cola) |
| DELETE | `/api/turn` | terminar o salir de la cola |
| GET | `/api/boards` | por placa: modelo y si está libre, ocupada o reiniciando; longitud de cada cola |
| POST | `/api/jobs` | subir un diseño (exige turno) |
| WS | `/ws/controls` | estado de la placa del turno (o de `?board=`) en solo lectura; las órdenes solo las acepta quien tiene el turno |
| GET | `/video`, `/api/snapshot` | de `?board=` (por defecto, la del turno o la primera) |

## Configuración (`[lab]`)

`turn_s = 600`, `extend_s = 300`, `extend_window_s = 180`, `idle_timeout_s = 120`, `queue_timeout_s = 30`, `max_waiting = 30`,
`compile_slots = 2`.

## Fuera de alcance

Autenticación real (etapa 5), reservas con hora, y prioridades.
