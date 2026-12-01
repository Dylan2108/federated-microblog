# Reproducción de los experimentos de la Fase 1

Estos scripts **no despliegan ni detienen el clúster como paso previo**: exigen que ya esté levantado
según [`docs/deploy.md`](../docs/despliegue.md#prototipo-ray-fase-1) (cabeza, tres workers con su
recurso, tres gateways y, opcionalmente, la UI). Al terminar, `server-b` queda con su worker y su gateway
arriba pero con el actor vacío: es el comportamiento que se quiere observar.

Sólo se necesita el venv de desarrollo (`httpx` ya está en `requirements-dev.txt`). Los scripts no
importan Ray en el host: el asistente que mata el actor se ejecuta dentro del contenedor `ray-head`, para
mantener la dependencia confinada a la imagen del prototipo.

## Ejecutar todo

```bash
.venv/bin/python -m pip install -r requirements-dev.txt   # si hace falta
.venv/bin/python experiments/run_f1.py
```

El comando crea `experiments/out/<fecha-hora>/` con un `report.json` y un `report.md` por experimento.
Esa carpeta está ignorada por Git.

## Ejecutar por partes

```bash
.venv/bin/python experiments/run_f1.py --only fault
.venv/bin/python experiments/run_f1.py --only idempotency
.venv/bin/python experiments/run_f1.py --only worker-death
```

`--only fault` deja el actor de `server-b` asesinado; en el modo normal (`all`), el propio comando
reinicia `gateway-b` antes de continuar. Si ejecutas los experimentos por partes, reinicia el gateway
entre `fault` y los demás (`docker restart gateway-b && sleep 10`).

El comando acepta `--count N` (por defecto, 100) y `--out <carpeta>`. Los scripts individuales también
pueden invocarse directamente y aceptan `--out`; `f1_fault.py` acepta además `--count`.

## Qué comprueba cada uno

| Script                 | Caso                        | Señal esperada                                                                                                                                                  |
| ---------------------- | --------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `f1_fault.py`        | Nunca empezó               | Un follow a un usuario registrado pero no resuelto antes del kill: HTTP 503, línea `app.http request`, **sin** `ray_delivery` para ese `request_id` |
| `f1_fault.py`        | Falló a mitad              | Algunas actividades con `start` + `error: ActorDiedError` en `server-a` y `activity_received` en `server-b`; la petición local terminó 200           |
| `f1_fault.py`        | Reintentos                  | Ninguno: todos los `attempt` valen 1 y no hay dos `start` con el mismo `activity_id`                                                                       |
| `f1_idempotency.py`  | Dos intentos, un efecto     | 202 + 202, `activity_received` + `activity_duplicate`, una sola `follow_created`                                                                           |
| `f1_worker_death.py` | Estado tras morir el worker | 200 → 503 al parar el worker → 503 al reiniciar sólo el worker → 200 al reiniciar el gateway, pero el usuario sondeo devuelve 404                            |

Los recuentos exactos de la ráfaga pueden variar con la velocidad de la máquina: lo estable es la
**estructura** de los casos, no el número de entregas interrumpidas. El dashboard HTTP de Ray está
deshabilitado en la imagen mínima; la evidencia se lee de `worker-*.out`, `ray status` y `ray.nodes()`,
