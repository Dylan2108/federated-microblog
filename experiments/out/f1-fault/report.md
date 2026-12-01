# f1-fault

```json
{
  "experiment": "f1-fault",
  "timestamp": "2026-12-01T04:41:36",
  "requested_follows": 100,
  "burst_seconds": 1.965,
  "client_statuses": {
    "200": 86,
    "503": 14
  },
  "kill_helper": "KILLED",
  "deliveries": {
    "starts": 86,
    "ends": 0,
    "errors": 86,
    "attempt_values": [
      "1"
    ]
  },
  "midflight": {
    "count": 86,
    "with_destination_effect": 57
  },
  "retries": {
    "count": 0,
    "activity_ids": []
  },
  "never_started": {
    "request_id": "f08a7684d040",
    "status": 503,
    "request_logs": 1,
    "delivery_logs": 0
  },
  "source": "exp4eecadcb"
}
```

## Evidencia

```text
Nunca empezó: {"ts": "2026-12-01T09:41:34", "level": "INFO", "logger": "app.http", "event": "request", "request_id": "f08a7684d040", "_ray_timestamp_ns": 1796118094820118620, "method": "POST", "path": "/api/users/exp4fbc4ca6@server-b/follow", "status": 503, "duration_ms": 7.6}
Interrumpida http://server-a:8000/activities/f609c24f-1226-42b6-b592-5a5ed2e4c531 (task_id=a46bb8530f4064fd696fc4dca6b24980f721318c01000000, pid=124):
{"ts": "2026-12-01T09:41:33", "level": "INFO", "logger": "prototype_ray.federation", "event": "ray_delivery", "request_id": "3974320d04ff", "_ray_timestamp_ns": 1796118093187708485, "activity_id": "http://server-a:8000/activities/f609c24f-1226-42b6-b592-5a5ed2e4c531", "to": "server-b", "task_id": "a46bb8530f4064fd696fc4dca6b24980f721318c01000000", "pid": 124, "attempt": 1, "phase": "start"}
{"ts": "2026-12-01T09:41:34", "level": "WARNING", "logger": "prototype_ray.federation", "event": "ray_delivery", "request_id": "3974320d04ff", "_ray_timestamp_ns": 1796118094459659255, "activity_id": "http://server-a:8000/activities/f609c24f-1226-42b6-b592-5a5ed2e4c531", "to": "server-b", "task_id": "a46bb8530f4064fd696fc4dca6b24980f721318c01000000", "pid": 124, "attempt": 1, "phase": "error", "error": "ActorDiedError"}
{"ts": "2026-12-01T09:41:33", "level": "INFO", "logger": "app.services.inbox", "event": "activity_received", "request_id": "c0a336b8e886", "_ray_timestamp_ns": 1796118093211302183, "activity_id": "http://server-a:8000/activities/f609c24f-1226-42b6-b592-5a5ed2e4c531", "type": "Follow"}
Reintentos observados: 0 (todos los intentos valen 1 en F1)
```
