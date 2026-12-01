"""Muerte del worker que aloja `server-b`: qué sobrevive y qué no.

Requiere el clúster Ray levantado. Al terminar, el worker y el gateway de `server-b` están arriba pero el
actor está vacío: es la semántica observada en F1, no un fallo del script.
"""

from __future__ import annotations

import argparse
import json
import time

import httpx

from f1_common import B, WORKER_B, check_cluster, register, sh, write_report


def status(url: str) -> int:
    try:
        return httpx.get(url, timeout=3).status_code
    except httpx.HTTPError:
        return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="experiments/out", help="carpeta de salida")
    args = parser.parse_args()
    check_cluster()

    username, _ = register(B)
    probe = f"{B}/users/{username}"
    before = status(probe)

    sh(f"docker stop {WORKER_B} >/dev/null")
    stopped_health = status(f"{B.replace('/api', '')}/health")

    sh(f"docker start {WORKER_B} >/dev/null")
    time.sleep(8)
    restarted_health = status(f"{B.replace('/api', '')}/health")

    sh("docker restart gateway-b >/dev/null")
    time.sleep(10)
    gateway_health = status(f"{B.replace('/api', '')}/health")
    after = status(probe)

    summary = {
        "experiment": "f1-worker-death",
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "probe_user": username,
        "user_before": before,
        "health_worker_stopped": stopped_health,
        "health_worker_restarted_gateway_stale": restarted_health,
        "health_gateway_restarted": gateway_health,
        "user_after": after,
        "state_survived": after == 200,
    }
    evidence = [
        f"GET {probe} antes: {before}",
        f"health con {WORKER_B} parado: {stopped_health}",
        f"health con worker reiniciado y gateway sin reiniciar: {restarted_health}",
        f"health tras reiniciar gateway-b: {gateway_health}",
        f"GET {probe} después: {after}",
    ]
    folder = write_report(args.out, "f1-worker-death", summary, evidence)
    print(f"Informe: {folder / 'report.md'}")
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
