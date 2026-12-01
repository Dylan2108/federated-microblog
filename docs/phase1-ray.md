# Fase 1: prototipo Ray

Este documento cierra la F1. Describe el camino real de una operación, el mapa de dependencias del
middleware y el experimento de fallo ejecutado. Ray aparece **sólo** en `prototype_ray/`;
la versión final no lo importa.

## 1. Componentes y ubicación

```text
                         red Docker `fediverse`
  navegador ──HTTP──> ui:8501 ──HTTP──> gateway-a / gateway-b / gateway-c  (8001-8003)
                                      │ FastAPI sin estado; `ray.init(address="auto")`
                                      │ node.handle.remote(method, url, headers, body)
                                      ▼
                    ┌──────────── nodo cabeza ────────────┐
                    │ GCS: nombres, namespace `fediverse` │
                    │ raylet de la cabeza                 │
                    │ dashboard HTTP deshabilitado (*)    │
                    └────────────────┬────────────────────┘
            ┌───────────────────────┼───────────────────────┐
            ▼                       ▼                       ▼
   worker-a (recurso          worker-b (recurso      worker-c (recurso
   `server-a`)                `server-b`)            `server-c`)
   raylet + object store      raylet + object store  raylet + object store
   actor `server-a`           actor `server-b`       actor `server-c`
   ─────────────────────────────────────────────────────────────
   InMemoryServer: FastAPI del contrato + MemoryRepos + RayFederation
```

- Los **gateways** también se registran como nodos Ray ligeros al hacer `ray.init(address="auto")`, pero no
  tienen el recurso `<dominio>`: no alojan al actor y no guardan estado. Si el actor muere, el gateway
  conserva un handle obsoleto y devuelve 503 hasta que se reinicia.
- Cada **worker** declara un recurso `{dominio: 1}`. Eso fija la colocación; sin él Ray puso los tres
  actores en el mismo worker en una prueba anterior y matar ese nodo tumbaba los tres servidores.
- Los actores son `detached`, con nombre igual al dominio, en el namespace `fediverse`, y **sin
  reinicios**. `max_restarts=0` es deliberado: al morir su worker se pierde el estado en memoria.
- `ServerNode = ray.remote(InMemoryServer)` es un **actor asíncrono**: `handle` es `async`, así que Ray
  intercala llamadas en un mismo hilo; no hay un hilo por petición.
- `InMemoryServer` reutiliza `create_app()` de `server/`: los routers son los mismos y sólo se sustituye
  `get_repos` por `MemoryRepos`. `httpx.ASGITransport` llama a esa app **dentro del worker**; no es una
  petición HTTP entre servidores.
- Ray 2.60.1. (*) El dashboard HTTP está deshabilitado en la imagen mínima: `/tmp/ray/session_latest/logs/dashboard.log`
  contiene `http server disabled` y faltan dependencias (`aiohttp`, `grpc`, `opentelemetry`). La evidencia
  se obtuvo con `ray status`, `ray.nodes()` y los ficheros `worker-*.out`.

## 2. Camino real de una operación

Ejemplo: `POST /api/users/bob@server-b/follow` desde la UI.

1. La UI llama por HTTP a `gateway-a:8001`. El gateway reenvía `method`, `url`, tres cabeceras y el cuerpo
   con `node.handle.remote(...)`. Eso devuelve un **`ObjectRef`**; `await` espera su resultado.
2. Ray serializa los argumentos, los publica en el **object store** del nodo del gateway y el scheduler
   entrega la task al actor con nombre `server-a`, fijado al worker con recurso `server-a`.
3. El actor ejecuta `InMemoryServer.handle` en su proceso (`pid=124` en la ejecución observada). Dentro del
   mismo worker, `httpx.ASGITransport` invoca la app FastAPI del contrato: middleware de `request_id`,
   router de usuarios y `services/follows.py`. `MemoryRepos` guarda el `Follow` en `pending` y hace commit
   en memoria.
4. Como `bob` es remoto, `activities.send` llama al puerto `RayFederation.deliver("server-b", activity)`.
   Registra `ray_delivery` con `activity_id`, `to`, `task_id` de Ray, `pid`, `attempt=1` y `phase=start`.
5. `ray.get_actor("server-b", namespace="fediverse")` resuelve el nombre en el **GCS**. Se hace una
   **segunda llamada remota** al actor destino con `("POST", "/api/inbox", headers, json(activity))`.
6. El worker de `server-b` ejecuta su propia app: `inbox.receive` mira si el `activity_id` ya está visto,
   aplica el handler `Follow`, hace commit en su `MemoryRepos` y devuelve `202`.
7. La task de vuelta termina; el source registra `phase=end` con `status=202` y `activity_sent`. El
   `ObjectRef` del gateway se resuelve a `(status, headers, body)` y el gateway responde HTTP 200.

**Qué se serializó:** los argumentos de las dos tasks (método, URL, cabeceras y bytes del cuerpo; en la
segunda, el dict de la actividad) y el resultado `(int, dict, bytes)`. No se serializa la app, la base de
datos ni el State de los actores.

**Intentos:** exactamente uno por entrega (`attempt=1`), sin reintentos en nuestro código ni observados en
Ray. **Supervivencia:** nada. `MemoryRepos` vive en el heap del actor; matar el worker destruye usuarios,
notas y relaciones de ese servidor. Detener y reiniciar sólo el worker no basta: hay que reiniciar el
gateway para que `get_or_create` cree un actor nuevo, y éste arranca vacío.

## 3. Mapa de dependencias del middleware

La tercera columna son preguntas abiertas para el rediseño; las decisiones se escriben en
`docs/decisiones.md` (F2.1), no en esta tabla.

| Requisito de aplicación                                | Responsabilidad de Ray en F1                                                                                                                     | Pregunta para el nativo (F2/F3)                                                             |
| ------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------- |
| Un servidor con estado propio y peticiones intercaladas | Actor asíncrono: proceso, buzón de llamadas y `MemoryRepos` dentro de él                                                                    | ¿Cómo dar estado propio y concurrencia sin un actor?                                      |
| Identificar al servidor por su dominio                  | Actor con nombre en el namespace `fediverse`; el GCS lo resuelve                                                                               | ¿Cómo resolver el dominio de un servidor sin el GCS?                                      |
| Llamar a otro servidor sin HTTP entre ellos             | Llamada remota: serialización, envío al worker y resultado                                                                                     | ¿Cómo entregar una actividad a otro servidor sin llamada remota de Ray?                   |
| No bloquear el bucle de eventos esperando la entrega    | `await` sobre un `ObjectRef`: cede el hilo del actor, aunque la petición sí espera al resultado                                            | ¿Cómo esperar la entrega sin bloquear el bucle de eventos ni perder el trabajo pendiente? |
| Evitar que la caída de un nodo tumbe varios servidores | Recurso `{dominio: 1}` y colocación forzada en un worker                                                                                      | ¿Cómo aislar los servidores para que la caída de un nodo no tumbe varios?                |
| Saber que un servidor murió                            | Excepción al invocarlo (`RayActorError`/`ActorDiedError` en el gateway, `RayError` en `deliver`): detección reactiva, sin health check | ¿Cómo detectar la caída de un servidor sin un actor que falle?                           |
| Correlacionar petición, entrega y worker               | `request_id` (formatter), `activity_id`, `task_id` y `pid` en los logs de `ray_delivery`                                               | ¿Cómo correlacionar petición, entrega y proceso ejecutor?                                |
| Transportar argumentos entre nodos                      | Object store y raylet de cada nodo                                                                                                               | ¿Cómo transportar argumentos entre nodos sin object store?                                |
| Que el actor sobreviva al gateway que lo creó          | Actor `detached`: reiniciar el gateway recupera el handle; si muere el actor, el gateway devuelve 503                                          | ¿Necesitamos un gateway separado o el servidor HTTP es el proceso durable?                 |

- **Actor.** Ray me permite expresar *un servidor como una unidad con estado y un método `handle`*; debajo
  necesita *un worker, un handle y un buzón de llamadas serializadas*; mi aplicación realmente exige
  *aislar el estado por dominio y admitir concurrencia*; en la versión nativa lo resolveré mediante *un
  proceso Python por servidor con repositorios y `asyncio`*, porque *el estado debe ser durable y no
  propiedad de un actor*.
- **Llamada remota.** Ray me permite expresar *“entrega esta actividad al servidor `server-b`”*; debajo
  necesita *serialización, object store y scheduling*; mi aplicación realmente exige *una entrega
  idempotente y observable*; en la versión nativa lo resolveré mediante *`httpx` + tabla `deliveries`*,
  porque *necesito reintentos y una semántica de fallo.
- **Actor con nombre.** Ray me permite expresar *el dominio como identidad del servidor*; debajo necesita
  *registro en el GCS y un namespace*; mi aplicación realmente exige *resolver `server-b` a su destino*;
  en la versión nativa lo resolveré mediante *configuración estática y DNS*, porque *la membresía es fija
  y no quiero un servicio de descubrimiento*.
- **`ObjectRef`.** Ray me permite expresar *el resultado pendiente de una task*; debajo necesita *un
  future distribuido y el object store*; mi aplicación realmente exige *esperar el resultado sin bloquear
  el bucle de eventos y conservar el trabajo pendiente*; en la versión nativa lo resolveré mediante
  *`httpx.AsyncClient` y un worker asyncio con tabla `deliveries`*, porque *el trabajo pendiente debe
  sobrevivir a un reinicio*.

## 4. Verificación antes de retirar Ray

- **Ejecución.** Concurrente entre servidores: las peticiones de distintos gateways y las tasks de
  federación. Secuencial dentro de un servidor: las llamadas a un mismo actor se intercalan en un hilo;
  no hay paralelismo real en su interior.
- **Datos.** State local del actor: usuarios, notas, follows, reposts, activities vistas y timelines en
  `MemoryRepos`. Durable: nada en F1; en F2 cada servidor tendrá PostgreSQL propio y una tabla
  `deliveries` local.
- **Scheduling.** Afecta al aislamiento, no a la corrección: sin `resources={dominio: 1}` varios servidores
  pueden caer juntos. Con él, matar un worker afecta a un solo dominio.
- **Fallos.** No hay `max_restarts`; un `ActorDiedError` no provoca reintento. Repetir una entrega es
  seguro en el receptor (deduplicación por `activity_id`), pero no hay nada que la repita en F1.
- **Observabilidad.** `task_id` y `pid` dicen qué worker ejecutó la task; `request_id` correlaciona la
  petición HTTP; `activity_id` correlaciona la actividad entre dos actores. Un retry se vería como dos
  `phase=start` con el mismo `activity_id`; **no apareció ninguno**.
- **Rediseño.** Necesitamos: entrega reintentable, durabilidad local y detección de caídas. Omitimos:
  consenso, líder y 2PC. La garantía que debe ser **más fuerte** que en el prototipo es la persistencia y
  la deduplicación: aquí un reinicio borra el id de actividades vistas; en F2 debe conservarse.

## 5. Experimento inicial

**Reproducción:** `.venv/bin/python experiments/run_f1.py` (detalles en
[`experiments/README.md`](../experiments/README.md)); los informes están en
`experiments/out/<experimento>/report.{json,md}`. **Hipótesis:** una entrega interrumpida
puede haber producido efecto en el destino aunque el source registre error; además, matar el worker
destruye el estado y deja al gateway con un handle inútil.

**Montaje.** Clúster Ray con cabeza, tres workers con recurso por dominio, tres gateways y UI; versión
2.60.1. Un usuario de `server-a` (`exp4eecadcb`) sigue 100 usuarios nuevos de `server-b` en ráfaga con
`httpx` asíncrono (1,965 s). Un asistente conectado al GCS dentro de `ray-head` hace
`ray.kill(ray.get_actor("server-b"))` justo al iniciar la ráfaga (`kill_helper=KILLED`). Se registra además
un usuario en `server-b` que no se sigue en la ráfaga para forzar el caso «nunca empezó». Después se envía
dos veces la misma actividad a `/api/inbox` para probar idempotencia, y se observa por separado la muerte
del worker.

**Resultados.**

| Caso                      | Evidencia                                                                                                                                                                                                                            | Conclusión                                                                                                               |
| ------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------- |
| Entrega que nunca empezó | Tras el kill, un follow al usuario registrado `never_dest` devuelve 503 (`request_id=f08a7684d040`): 1 línea `app.http request` y 0 líneas `ray_delivery` para ese id. En la ráfaga, 14 de 100 peticiones devolvieron 503 | Sin actor no se resuelve el perfil remoto; no se crea actividad                                                           |
| Falló a mitad            | 86 `start` + 86 `error` (`ActorDiedError`), 0 `end`; 57 de esas 86 tienen `activity_received` en `server-b` (p. ej. `…f609c24f…`, start 09:41:33 / error 09:41:34)                                                   | El destino aplicó la actividad aunque el source registrara error: «no obtuve respuesta» no significa «no se aplicó» |
| Reintentada               | Ninguna: `starts=86`, `ends=0`, `errors=86`, `attempt_values=["1"]`, `retries.count=0`                                                                                                                                     | F1 no reintenta; un retry futuro se vería como dos `start` con el mismo `activity_id`                                |
| Dos intentos, un efecto   | Misma actividad `…880751c4…` enviada dos veces a `/api/inbox`: 202 + 202, `activity_received`=1, `activity_duplicate`=1, `follow_created`=1                                                                              | La deduplicación por `activity_id` evita efectos duplicados mientras el actor viva                                     |

Ejemplo de la entrega interrumpida (source, worker de `server-a`):

```json
{"ts": "2026-12-01T09:41:33", "level": "INFO", "logger": "prototype_ray.federation", "event": "ray_delivery", "request_id": "3974320d04ff", "_ray_timestamp_ns": 1796118093187708485, "activity_id": "http://server-a:8000/activities/f609c24f-1226-42b6-b592-5a5ed2e4c531", "to": "server-b", "task_id": "a46bb8530f4064fd696fc4dca6b24980f721318c01000000", "pid": 124, "attempt": 1, "phase": "start"}
{"ts": "2026-12-01T09:41:34", "level": "WARNING", "logger": "prototype_ray.federation", "event": "ray_delivery", "request_id": "3974320d04ff", "_ray_timestamp_ns": 1796118094459659255, "activity_id": "http://server-a:8000/activities/f609c24f-1226-42b6-b592-5a5ed2e4c531", "to": "server-b", "task_id": "a46bb8530f4064fd696fc4dca6b24980f721318c01000000", "pid": 124, "attempt": 1, "phase": "error", "error": "ActorDiedError"}
```

Y en el destino, para el mismo `activity_id`:

```json
{"ts": "2026-12-01T09:41:33", "level": "INFO", "logger": "app.services.inbox", "event": "activity_received", "request_id": "c0a336b8e886", "_ray_timestamp_ns": 1796118093211302183, "activity_id": "http://server-a:8000/activities/f609c24f-1226-42b6-b592-5a5ed2e4c531", "type": "Follow"}
```

Dos intentos, un efecto (worker de `server-b`):

```json
{"ts": "2026-12-01T09:41:49", "level": "INFO", "logger": "app.services.inbox", "event": "activity_received", "request_id": "9e0623945f5b", "_ray_timestamp_ns": 1796118109147659731, "activity_id": "http://server-a:8000/activities/880751c4-e9be-4414-b63d-30b34178a283", "type": "Follow"}
{"ts": "2026-12-01T09:41:49", "level": "INFO", "logger": "app.services.inbox", "event": "activity_duplicate", "request_id": "cb2ed28df598", "_ray_timestamp_ns": 1796118109247181465, "activity_id": "http://server-a:8000/activities/880751c4-e9be-4414-b63d-30b34178a283", "type": "Follow"}
{"ts": "2026-12-01T09:41:49", "level": "INFO", "logger": "app.services.follows", "event": "follow_created", "request_id": "9e0623945f5b", "_ray_timestamp_ns": 1796118109195613336, "follower_id": "http://server-a:8000/users/remoteidem", "followed_id": "http://server-b:8000/users/expefff140d", "state": "accepted"}
```

**Muerte del worker (observada por separado).** Usuario sondeo `exp91184ed8`:

```text
GET http://localhost:8002/api/users/exp91184ed8 antes:   200
health con ray-worker-b parado:                            0   # sin respuesta HTTP
health con worker reiniciado y gateway sin reiniciar:     503   # handle obsoleto
health tras reiniciar gateway-b:                           200
GET http://localhost:8002/api/users/exp91184ed8 después:  404   # el actor nuevo está vacío
state_survived: false
```

**Puerta de salida.** Ray resuelve en F1 el transporte, el direccionamiento por nombre, la concurrencia y
la colocación; nuestro código aporta el contrato, la idempotencia, el formato de actividades y la decisión
de no reintentar. Lo que debe sobrevivir en F2 es el comportamiento observable del contrato, no el estado
del actor: la replicación, los reintentos y la recuperación se escribirán en `server/`, con PostgreSQL como
almacenamiento local y HTTP como único transporte. La semántica de fallo **observada** —no supuesta— es:
entrega de mejor esfuerzo, sin retry, con posible efecto aplicado en el destino (57 de 86 entregas) pese al
`error` en el source, y pérdida total del estado al morir el worker.
