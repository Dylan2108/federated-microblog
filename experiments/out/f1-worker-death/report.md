# f1-worker-death

```json
{
  "experiment": "f1-worker-death",
  "timestamp": "2026-12-01T04:42:25",
  "probe_user": "exp91184ed8",
  "user_before": 200,
  "health_worker_stopped": 0,
  "health_worker_restarted_gateway_stale": 503,
  "health_gateway_restarted": 200,
  "user_after": 404,
  "state_survived": false
}
```

## Evidencia

```text
GET http://localhost:8002/api/users/exp91184ed8 antes: 200
health con ray-worker-b parado: 0
health con worker reiniciado y gateway sin reiniciar: 503
health tras reiniciar gateway-b: 200
GET http://localhost:8002/api/users/exp91184ed8 después: 404
```
