# Contrato observable

Este documento define **lo que ve un cliente** del sistema: las operaciones de la API HTTP, sus entradas,
salidas y errores, y la semántica que se puede observar desde fuera (cuándo se ve una publicación, quién la ve,
qué pasa con ediciones y borrados). No describe cómo está construido por dentro.

Es el mismo contrato para las dos versiones del sistema (el prototipo de la F1 y la versión nativa de la F2), y los
tests de `tests/e2e/` lo comprueban contra ambas.


---

## 1. Conceptos

| Concepto                         | Descripción                                                                                                                                                                                                  |
| -------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Servidor**               | Cada instancia independiente del sistema. Tiene un **dominio** (`server-a`, `server-b`, `server-c`) y sus propios usuarios y datos. En local escuchan en `localhost:8001`, `8002` y `8003`. |
| **Usuario local / remoto** | Para un servidor, un usuario es *local* si está registrado en él y *remoto* si pertenece a otro servidor.                                                                                               |
| **Handle**                 | Forma de nombrar a un usuario. Desde su propio servidor basta el nombre (`ana`); de forma completa es `ana@server-a`. Se acepta también con `@` inicial (`@ana@server-a`).                           |
| **Id**                     | Identificador global de un usuario o una nota: una URL única en toda la red (por ejemplo, `http://server-a:8000/notes/3f2c…`). Los clientes la tratan como un texto opaco.                                |
| **Nota**                   | Publicación corta (1–500 caracteres) con una **visibilidad**.                                                                                                                                         |
| **Republicación**         | Un usuario comparte la nota de otro con sus propios seguidores.                                                                                                                                               |
| **Cuenta privada**         | Cuenta que debe aprobar cada solicitud de seguimiento.                                                                                                                                                        |

Un cliente siempre habla con **un único servidor**: el de su usuario. Para interactuar con usuarios de otros
servidores usa sus handles completos y es ese servidor quien se comunica con los demás.

---

## 2. Convenciones

- Base de todas las rutas: `http://<servidor>/api`. Cuerpos y respuestas en JSON.
- **Autenticación:** cabecera `Authorization: Bearer <token>`, con el token que devuelve `POST /api/login`.
  Un token **sólo es válido en el servidor que lo emitió** y caduca a los 7 días.
- Columna **Auth** de las tablas: **sí** = obligatoria; **opc.** = opcional, cambia lo que se ve; **no** = pública.
- **Errores:** siempre con el formato `{"detail": "mensaje"}`, salvo el 422, que lista los campos inválidos.

| Código | Significado                                                                                                 |
| ------- | ----------------------------------------------------------------------------------------------------------- |
| 400     | Operación no permitida por las reglas (p. ej. seguirse a sí mismo)                                        |
| 401     | Falta el token, no es válido o ha caducado; o credenciales incorrectas                                     |
| 403     | El usuario no tiene permiso sobre ese recurso (p. ej. editar una nota ajena)                                |
| 404     | El recurso no existe **o el usuario no puede verlo** (no se distingue, para no revelar su existencia) |
| 409     | Conflicto (p. ej. nombre de usuario ya registrado)                                                          |
| 422     | Datos de entrada inválidos                                                                                 |
| 503     | Hace falta otro servidor y no responde, y no hay copia local                                                |

- **Listas:** las de notas (`GET /api/users/{handle}/notes` y las timelines) aceptan `?limit=` (1–200, por
  defecto 50) y vienen ordenadas de más reciente a más antigua. `followers`, `following` y `follow-requests`
  devuelven la lista completa, sin paginación.
- **Ids de notas en las rutas:** como son URLs, se pasan como parámetro de consulta `?id=` (codificado).
- **Trazabilidad:** toda respuesta lleva la cabecera `X-Request-ID`. Si el cliente la envía, se reutiliza su
  valor; si no, el servidor genera uno. Sirve para localizar la petición en los logs del servidor.

---

## 3. Representaciones

**Usuario (`User`)**

```json
{
  "id": "http://server-a:8000/users/ana",
  "username": "ana",
  "domain": "server-a",
  "handle": "ana@server-a",
  "display_name": "Ana",
  "is_local": true,
  "locked": false
}
```

`locked` = cuenta privada. Nunca se devuelven contraseñas, hashes ni claves.

**Nota (`Note`)**

```json
{
  "id": "http://server-a:8000/notes/3f2c…",
  "author": { …User… },
  "content": "hola mundo",
  "visibility": "public",
  "published": "2026-10-11T10:00:00Z",
  "updated": null,
  "reposted_by": null
}
```

- `visibility`: `public` | `unlisted` | `followers` (ver §6).
- `updated`: fecha de la última edición, o `null`.
- `reposted_by`: sólo en timelines. Si la nota aparece porque alguien la republicó, el `User` que lo hizo;
  si no, `null`.

**Solicitud de seguimiento:** se representa con el `User` que la envía.

---

## 4. Operaciones

### 4.1 Identidad

| Método y ruta              | Auth | Entrada                                 | Respuesta       | Errores                  |
| --------------------------- | ---- | --------------------------------------- | --------------- | ------------------------ |
| `POST /api/register`      | no   | `{username, password, display_name?}` | 201 `User`    | 409 nombre en uso · 422 |
| `POST /api/login`         | no   | `{username, password}`                | 200 `{token}` | 401                      |
| `GET /api/me`             | sí  | —                                      | 200 `User`    | 401                      |
| `PATCH /api/me`           | sí  | `{display_name?, locked?}`            | 200 `User`    | 401 · 422               |
| `GET /api/users/{handle}` | no   | —                                      | 200 `User`    | 404 · 503               |

- `username`: minúsculas, dígitos y `_`, de 1 a 30 caracteres. `password`: al menos 6 caracteres.
  `display_name`: hasta 50 caracteres; si se omite, es el `username`.
- `GET /api/users/{handle}` con un handle **remoto** devuelve el usuario tal como lo conoce este servidor. Si no lo
  conoce todavía, lo consulta a su servidor de origen: 404 si no existe allí; 503 si ese servidor no responde.
- Pasar `locked` de `true` a `false` acepta automáticamente las solicitudes pendientes.

### 4.2 Grafo de seguimiento

| Método y ruta                                   | Auth | Entrada | Respuesta       | Errores                                    |
| ------------------------------------------------ | ---- | ------- | --------------- | ------------------------------------------ |
| `POST /api/users/{handle}/follow`              | sí  | —      | 200 `{state}` | 400 a sí mismo · 401 · 404 · 503       |
| `DELETE /api/users/{handle}/follow`            | sí  | —      | 204             | 401 · 404                                 |
| `GET /api/users/{username}/followers`          | no   | —      | 200 `[User]`  | 404                                        |
| `GET /api/users/{username}/following`          | no   | —      | 200 `[User]`  | 404                                        |
| `GET /api/me/follow-requests`                  | sí  | —      | 200 `[User]`  | 401                                        |
| `POST /api/me/follow-requests/{handle}/accept` | sí  | —      | 204             | 401 · 404 usuario o solicitud inexistente |
| `POST /api/me/follow-requests/{handle}/reject` | sí  | —      | 204             | 401 · 404 usuario inexistente             |

- `state` es `"accepted"` o `"pending"`:
  - Usuario **local** con cuenta pública → `accepted` inmediatamente.
  - Cuenta **privada** → `pending` hasta que el seguido acepte.
  - Usuario **remoto** → siempre `pending` al principio, y pasa a `accepted` cuando su servidor lo confirma (§7.2).
- Seguir dos veces, dejar de seguir a quien no se sigue, aceptar o rechazar dos veces: **sin efecto y sin error**
  (operaciones idempotentes, se pueden reintentar).
- Dejar de seguir también cancela una solicitud pendiente.
- Aceptar a quien ya es seguidor no hace nada (204); aceptar sin solicitud ni seguimiento previo es 404.
  Rechazar sin solicitud pendiente (p. ej. por segunda vez) no hace nada (204). Rechazar no sirve para quitar a
  un seguidor ya aceptado.
- `followers` y `following` sólo existen para usuarios **de este servidor** (con un handle remoto, 404) e incluyen
  únicamente relaciones `accepted`.

### 4.3 Publicaciones

| Método y ruta                    | Auth | Entrada                    | Respuesta      | Errores                                 |
| --------------------------------- | ---- | -------------------------- | -------------- | --------------------------------------- |
| `POST /api/notes`               | sí  | `{content, visibility?}` | 201 `Note`   | 401 · 422                              |
| `GET /api/notes?id=`            | opc. | —                         | 200 `Note`   | 404                                     |
| `PATCH /api/notes?id=`          | sí  | `{content}`              | 200 `Note`   | 401 · 403 no es el autor · 404 · 422 |
| `DELETE /api/notes?id=`         | sí  | —                         | 204            | 401 · 403 no es el autor · 404        |
| `POST /api/notes/repost?id=`    | sí  | —                         | 204            | 401 · 403 no republicable · 404       |
| `DELETE /api/notes/repost?id=`  | sí  | —                         | 204            | 401 · 404                              |
| `GET /api/users/{handle}/notes` | opc. | —                         | 200 `[Note]` | 404                                     |

- `visibility` por defecto: `public`. No se puede cambiar al editar; editar sólo cambia `content` y fija `updated`.
- Sólo el autor puede editar o borrar, y sólo desde su propio servidor.
- **Borrar** es idempotente: borrar una nota ya borrada por su autor devuelve 204.
- **Republicar** sólo se permite con notas `public` o `unlisted` (con `followers`, 403). Republicar dos veces o
  deshacer una republicación inexistente: sin efecto y sin error.
- `GET /api/users/{handle}/notes` con un usuario remoto devuelve **las notas suyas que este servidor ha recibido**,
  no una consulta en directo a su servidor.
- **Publicar no es idempotente:** reintentar un `POST /api/notes` crea otra nota.

### 4.4 Timelines

| Método y ruta                   | Auth | Contenido                                                                   |
| -------------------------------- | ---- | --------------------------------------------------------------------------- |
| `GET /api/timelines/home`      | sí  | Notas propias, de las cuentas seguidas (`accepted`) y sus republicaciones |
| `GET /api/timelines/local`     | no   | Notas `public` de usuarios de este servidor                               |
| `GET /api/timelines/federated` | no   | Notas `public` que este servidor conoce, locales y remotas                |

- Orden por fecha de publicación de la nota, de más reciente a más antigua. Una republicación se ordena por la fecha
  en que se republicó.
- Una misma nota aparece **una sola vez** en la home, aunque la hayan republicado varias cuentas seguidas
  (se muestra la republicación más reciente).
- Al seguir a alguien, sus 20 notas más recientes visibles para el seguidor entran en su home. Al dejar de seguirle,
  salen todas.

### 4.5 Estado del servidor

| Método y ruta  | Auth | Respuesta                                      |
| --------------- | ---- | ---------------------------------------------- |
| `GET /health` | no   | 200 `{"status": "ok", "domain": "server-a"}` |

---

## 5. Ejemplo de uso entre servidores

```
1. ana se registra en server-a y beto en server-b.
2. ana (en server-a):  POST /api/users/beto@server-b/follow   → 200 {"state": "pending"}
3. Poco después:       GET  /api/users/ana/following           → [beto@server-b]   (state accepted)
4. beto (en server-b): POST /api/notes {"content": "hola"}     → 201
5. Poco después:       GET  /api/timelines/home  (ana, en server-a) → incluye "hola" de beto@server-b
6. beto:               DELETE /api/notes?id=…                  → 204
7. Poco después:       la nota desaparece de la home de ana.
```

"Poco después" significa: en cuanto los servidores implicados se comunican (§7).

---

## 6. Visibilidad: quién ve cada nota

| Dónde                                                               | `public` | `unlisted` | `followers` |
| -------------------------------------------------------------------- | ---------- | ------------ | ------------- |
| Home del autor                                                       | ✅         | ✅           | ✅            |
| Home de un seguidor (`accepted`)                                   | ✅         | ✅           | ✅            |
| Home de un seguidor `pending` o de un no seguidor                  | —         | —           | —            |
| Timeline local / federada                                            | ✅         | ❌           | ❌            |
| Perfil del autor, visto por cualquiera                               | ✅         | ✅           | ❌            |
| Perfil del autor, visto por un seguidor `accepted` o por él mismo | ✅         | ✅           | ✅            |
| `GET /api/notes?id=` por un no seguidor                            | ✅         | ✅           | 404           |
| Se puede republicar                                                  | ✅         | ✅           | ❌            |

Una nota `followers` **sólo se envía** a los servidores donde el autor tiene seguidores aceptados.

---

## 7. Semántica observable

### 7.1 Propiedad y confirmación

- Cada usuario y cada nota **pertenecen a su servidor de origen**. Sólo ese servidor acepta cambios sobre ellos
  (editar, borrar, aceptar solicitudes).
- Una respuesta 2xx significa que la operación **ya está aplicada en el servidor que respondió** (en la versión
  nativa, además, guardada de forma duradera; ver §7.5). No significa que los demás servidores la hayan recibido.

### 7.2 Propagación entre servidores

- Lo que un usuario hace se propaga a los demás servidores **de forma asíncrona y eventual**: si todos los servidores
  están disponibles, se refleja en segundos; si alguno no lo está, cuando vuelva.
- Mientras se propaga, distintos servidores pueden mostrar **vistas distintas** del mismo estado. Por ejemplo, una
  nota ya visible en `server-b` todavía no ha llegado a la home de `ana` en `server-a`.
- Si un servidor no está disponible, los usuarios de los demás **siguen pudiendo usar su servidor** con normalidad.
  Las operaciones que necesitan al servidor caído (seguir a uno de sus usuarios por primera vez) devuelven 503 o
  quedan en `pending`.
- Una nota que llega con retraso se coloca en la home **según su fecha de publicación**, no según cuándo llegó.

### 7.3 Ediciones y borrados remotos

- **Edición:** cada servidor acaba mostrando la versión con el `updated` más reciente (gana la última escritura).
  Una edición antigua que llega tarde no sustituye a una más nueva.
- **Borrado:** la nota desaparece inmediatamente del servidor del autor y, de forma eventual, del resto, incluidas
  sus republicaciones. **Una nota borrada no vuelve a aparecer**, aunque algún servidor reciba tarde su publicación
  original.
- El borrado en otros servidores es de **mejor esfuerzo**: el sistema no puede impedir que un servidor ajeno conserve
  una copia.

### 7.4 Reintentos y duplicados

- Se pueden reintentar con seguridad: seguir, dejar de seguir, aceptar, rechazar, borrar, republicar y deshacer la
  republicación, editar (con el mismo contenido) y todas las lecturas.
- No es seguro reintentar `POST /api/notes` ni `POST /api/register` (el segundo devuelve 409).
- Si un servidor recibe dos veces la misma acción de otro servidor, el resultado es el mismo que si la recibiera una
  vez: no se duplican notas, seguimientos ni entradas de timeline.

### 7.5 Garantías y objetivos

| Tipo                                        | Afirmación                                                                                                                                                                                                                    |
| ------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **Garantía**                         | Una nota `followers` nunca es visible por esta API para quien no sea su autor o un seguidor aceptado.                                                                                                                        |
| **Garantía**                         | Una nota borrada no vuelve a aparecer en ningún servidor que haya recibido el borrado.                                                                                                                                        |
| **Garantía**                         | Una acción entre servidores repetida no tiene efectos duplicados.                                                                                                                                                             |
| **Garantía**                         | Sólo el autor puede editar o borrar sus notas; sólo el seguido puede aceptar o rechazar sus solicitudes.                                                                                                                     |
| **Garantía (sólo versión nativa)** | Una operación confirmada (2xx) no se pierde aunque el servidor se reinicie. El prototipo de la F1 guarda el estado en memoria y **no** la ofrece: es una diferencia deliberada que se mide en la comparación de la F3. |
| **Objetivo**                          | Con todos los servidores disponibles, una acción se refleja en los demás en pocos segundos.                                                                                                                                  |
| **Objetivo**                          | Tras reparar una caída o una partición, todos los servidores convergen al mismo estado sin intervención.                                                                                                                    |

Las garantías se comprueban en la F3 con fallos inyectados; los objetivos se miden.

---

## 8. Fuera del contrato

- Respuestas a notas, menciones, bloqueos y borrado de cuenta (opcionales; si se añaden, se registran en §10).
- Edición de la visibilidad de una nota ya publicada.
- Paginación por cursor (sólo `limit`).
- Recuperación de contraseña y revocación de tokens.
- Compatibilidad con otros sistemas federados: el protocolo entre servidores es propio, aunque se inspira en
  ActivityPub, y no se afirma compatibilidad con ninguna implementación.

---
