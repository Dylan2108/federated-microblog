# f1-idempotency

```json
{
  "experiment": "f1-idempotency",
  "timestamp": "2026-12-01T04:41:49",
  "activity_id": "http://server-a:8000/activities/880751c4-e9be-4414-b63d-30b34178a283",
  "statuses": [
    202,
    202
  ],
  "inbox_events": {
    "activity_received": 1,
    "activity_duplicate": 1
  },
  "follow_created": 1,
  "single_effect": true
}
```

## Evidencia

```text
{"ts": "2026-12-01T09:41:49", "level": "INFO", "logger": "app.services.inbox", "event": "activity_received", "request_id": "9e0623945f5b", "_ray_timestamp_ns": 1796118109147659731, "activity_id": "http://server-a:8000/activities/880751c4-e9be-4414-b63d-30b34178a283", "type": "Follow"}
{"ts": "2026-12-01T09:41:49", "level": "INFO", "logger": "app.services.inbox", "event": "activity_duplicate", "request_id": "cb2ed28df598", "_ray_timestamp_ns": 1796118109247181465, "activity_id": "http://server-a:8000/activities/880751c4-e9be-4414-b63d-30b34178a283", "type": "Follow"}
{"ts": "2026-12-01T09:41:49", "level": "INFO", "logger": "app.services.follows", "event": "follow_created", "request_id": "9e0623945f5b", "_ray_timestamp_ns": 1796118109195613336, "follower_id": "http://server-a:8000/users/remoteidem", "followed_id": "http://server-b:8000/users/expefff140d", "state": "accepted"}
```
