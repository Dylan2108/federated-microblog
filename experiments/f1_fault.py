"""Experimento inicial: ráfaga de follows contra `server-b` y muerte del actor.

Reproduce tres casos de `docs/fase1-ray.md` §5: entrega que nunca empezó, entrega interrumpida a mitad
y ausencia de reintentos. La deduplicación se comprueba en `f1_idempotency.py`. Requiere el clúster Ray
levantado; NO lo monta.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import time
from collections import Counter, defaultdict

import httpx

from f1_common import (
    A,
    B,
    HEAD,
    KILL_ACTOR_CODE,
    WORKER_A,
    WORKER_B,
    check_cluster,
    register,
    sh,
    worker_events,
    write_report,
)


def deliveries(events: list[dict]) -> list[dict]:
    return [
        e for e in events
        if e.get("event") == "ray_delivery" and e.get("to") == "server-b"
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=100, help="follows concurrentes (por defecto, 100)")
    parser.add_argument("--out", default="experiments/out", help="carpeta de salida")
    args = parser.parse_args()
    check_cluster()

    source, headers = register(A)
    dests = [register(B)[0] for _ in range(args.count)]
    # Se registra antes del kill pero NO se sigue en la ráfaga: garantiza el caso "nunca empezó".
    never_dest, _ = register(B)

    baseline = len(deliveries(worker_events(WORKER_A)))
    killer = subprocess.Popen(
        ["docker", "exec", "-i", HEAD, "python", "-u", "-c", KILL_ACTOR_CODE],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    ready_lines = []
    while True:
        line = killer.stdout.readline()
        if not line:
            break
        ready_lines.append(line.strip())
        if "READY" in line:
            break
    ready = " | ".join(ready_lines)
    if "READY" not in ready:
        raise RuntimeError(f"El asistente de kill no arrancó: {ready}")

    async def burst() -> list[object]:
        killer.stdin.write("go\n")
        killer.stdin.flush()
        async with httpx.AsyncClient(timeout=15) as client:
            requests = [
                client.post(f"{A}/users/{d}@server-b/follow", headers=headers) for d in dests
            ]
            return await asyncio.gather(*requests, return_exceptions=True)

    started = time.monotonic()
    results = asyncio.run(burst())
    duration = round(time.monotonic() - started, 3)
    killed_lines = []
    while True:
        line = killer.stdout.readline()
        if not line:
            break
        killed_lines.append(line.strip())
        if "KILLED" in line:
            break
    killed = " | ".join(killed_lines)

    # Después del kill, el perfil de `never_dest` ya no se puede resolver: no se crea actividad.
    never = httpx.post(f"{A}/users/{never_dest}@server-b/follow", headers=headers, timeout=10)
    never_rid = never.headers.get("x-request-id", "")

    time.sleep(1)
    source_events = worker_events(WORKER_A)
    dest_events = worker_events(WORKER_B)
    sent = deliveries(source_events)[baseline:]
    request_lines = [e for e in source_events if e.get("event") == "request"]
    dest_by_activity = defaultdict(list)
    for event in dest_events:
        if event.get("activity_id"):
            dest_by_activity[event["activity_id"]].append(event.get("event"))

    by_activity: dict[str, dict] = defaultdict(lambda: {"phases": [], "request_ids": set()})
    for event in sent:
        entry = by_activity[event["activity_id"]]
        entry["phases"].append(event.get("phase"))
        entry["request_ids"].add(event.get("request_id", ""))
        entry["task_id"] = event.get("task_id")
        entry["pid"] = event.get("pid")
        entry["error"] = event.get("error")

    midflight = [
        aid for aid, info in by_activity.items()
        if "start" in info["phases"] and "error" in info["phases"]
    ]
    with_effect = [aid for aid in midflight if "activity_received" in dest_by_activity.get(aid, [])]
    retries = [aid for aid, info in by_activity.items() if info["phases"].count("start") > 1]
    never_lines = [e for e in request_lines if e.get("request_id") == never_rid]
    never_delivery = [e for e in source_events if e.get("request_id") == never_rid and e.get("event") == "ray_delivery"]

    statuses = Counter("exc" if isinstance(r, Exception) else r.status_code for r in results)
    summary = {
        "experiment": "f1-fault",
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "requested_follows": args.count,
        "burst_seconds": duration,
        "client_statuses": dict(statuses),
        "kill_helper": killed,
        "deliveries": {
            "starts": sum(info["phases"].count("start") for info in by_activity.values()),
            "ends": sum(info["phases"].count("end") for info in by_activity.values()),
            "errors": sum(info["phases"].count("error") for info in by_activity.values()),
            "attempt_values": sorted({str(e.get("attempt")) for e in sent}),
        },
        "midflight": {"count": len(midflight), "with_destination_effect": len(with_effect)},
        "retries": {"count": len(retries), "activity_ids": retries[:5]},
        "never_started": {
            "request_id": never_rid,
            "status": never.status_code,
            "request_logs": len(never_lines),
            "delivery_logs": len(never_delivery),
        },
        "source": source,
    }

    evidence: list[str] = []
    never_line = never_lines[0] if never_lines else {}
    evidence.append("Nunca empezó: " + json.dumps(never_line, ensure_ascii=False))
    for aid in with_effect[:1]:
        info = by_activity[aid]
        evidence.append(f"Interrumpida {aid} (task_id={info['task_id']}, pid={info['pid']}):")
        for event in sent:
            if event["activity_id"] == aid:
                evidence.append(json.dumps(event, ensure_ascii=False))
        for event in dest_events:
            if event.get("activity_id") == aid and event.get("event") in {
                "activity_received", "follow_created", "follow_accepted"
            }:
                evidence.append(json.dumps(event, ensure_ascii=False))
    evidence.append(f"Reintentos observados: {len(retries)} (todos los intentos valen 1 en F1)")

    folder = write_report(args.out, "f1-fault", summary, evidence)
    print(f"Informe: {folder / 'report.md'}")
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
