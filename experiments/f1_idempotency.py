"""Dos entregas del mismo `activity_id` al buzón: comprueba que sólo hay un efecto."""

from __future__ import annotations

import argparse
import json
import time
import uuid
from collections import Counter

import httpx

from f1_common import B, WORKER_B, check_cluster, register, worker_events, write_report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="experiments/out", help="carpeta de salida")
    args = parser.parse_args()
    check_cluster()

    username, headers = register(B)
    me = httpx.get(f"{B}/me", headers=headers, timeout=5).json()
    activity = {
        "id": f"http://server-a:8000/activities/{uuid.uuid4()}",
        "type": "Follow",
        "actor": {
            "id": "http://server-a:8000/users/remoteidem",
            "username": "remoteidem",
            "domain": "server-a",
            "display_name": "Remote",
            "locked": False,
        },
        "object": me["id"],
    }

    responses = [
        httpx.post(f"{B}/inbox", json=activity, timeout=5) for _ in range(2)
    ]
    status = [r.status_code for r in responses]
    all_events = worker_events(WORKER_B)
    events = [e for e in all_events if e.get("activity_id") == activity["id"]]
    inbox_events = Counter(e.get("event") for e in events)
    effects = [
        e for e in all_events
        if e.get("event") == "follow_created"
        and e.get("follower_id") == activity["actor"]["id"]
        and e.get("followed_id") == me["id"]
    ]

    summary = {
        "experiment": "f1-idempotency",
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "activity_id": activity["id"],
        "statuses": status,
        "inbox_events": dict(inbox_events),
        "follow_created": len(effects),
        "single_effect": inbox_events["activity_received"] == 1
        and inbox_events["activity_duplicate"] == 1
        and len(effects) == 1,
    }
    evidence = [json.dumps(e, ensure_ascii=False) for e in events] + [
        json.dumps(e, ensure_ascii=False) for e in effects
    ]
    folder = write_report(args.out, "f1-idempotency", summary, evidence)
    print(f"Informe: {folder / 'report.md'}")
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
