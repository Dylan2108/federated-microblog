"""Utilidades compartidas por los experimentos de la Fase 1.

No importa Ray: el asistente que mata el actor se ejecuta dentro del contenedor de la cabeza, así que la
dependencia sigue confinada a `prototype_ray/` y a la imagen Ray. Los scripts NO montan el clúster:
exigen que ya esté levantado según `docs/despliegue.md`.
"""

from __future__ import annotations

import json
import subprocess
import uuid
from pathlib import Path

import httpx

A = "http://localhost:8001/api"
B = "http://localhost:8002/api"
PASSWORD = "secreto1"
WORKER_A = "ray-worker-a"
WORKER_B = "ray-worker-b"
HEAD = "ray-head"

# Se ejecuta en la cabeza: ray.init tarda, así que avisa de que está listo antes de leer la señal.
KILL_ACTOR_CODE = (
    "import sys, ray; "
    "ray.init(address='auto', namespace='fediverse', log_to_driver=False); "
    "print('READY', flush=True); "
    "sys.stdin.readline(); "
    "ray.kill(ray.get_actor('server-b')); "
    "print('KILLED', flush=True)"
)


def sh(cmd: str, *, check: bool = True) -> str:
    proc = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise RuntimeError(f"{cmd}: {proc.stderr.strip() or proc.stdout.strip()}")
    return proc.stdout


def worker_events(container: str) -> list[dict]:
    """Lee los logs de worker y devuelve sólo las líneas JSON que entiende el experimento."""
    out = sh(
        f"docker exec {container} sh -c "
        "\"cat /tmp/ray/session_latest/logs/worker-*.out 2>/dev/null || true\""
    )
    events = []
    for line in out.splitlines():
        try:
            data = json.loads(line)
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(data, dict):
            events.append(data)
    return events


def register(base: str) -> tuple[str, dict]:
    username = f"exp{uuid.uuid4().hex[:8]}"
    httpx.post(
        f"{base}/register",
        json={"username": username, "password": PASSWORD, "display_name": username},
        timeout=5,
    ).raise_for_status()
    token = httpx.post(
        f"{base}/login", json={"username": username, "password": PASSWORD}, timeout=5
    ).json()["token"]
    return username, {"Authorization": f"Bearer {token}"}


def check_cluster() -> None:
    for url in (A, B):
        try:
            httpx.get(f"{url.replace('/api', '')}/health", timeout=2).raise_for_status()
        except httpx.HTTPError as exc:
            raise SystemExit(
                f"No responde {url}. Levanta el clúster Ray como indica docs/despliegue.md antes de reproducir."
            ) from exc


def write_report(out: str | Path, name: str, summary: dict, evidence: list[str]) -> Path:
    """Escribe `report.json` y `report.md` en `out` y devuelve la carpeta."""
    folder = Path(out) / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "report.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
    lines = [f"# {name}", "", "```json", json.dumps(summary, indent=2, ensure_ascii=False), "```", ""]
    if evidence:
        lines += ["## Evidencia", "", "```text", *evidence, "```", ""]
    (folder / "report.md").write_text("\n".join(lines))
    return folder
