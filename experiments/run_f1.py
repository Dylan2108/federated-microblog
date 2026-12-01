"""Ejecuta los experimentos de la Fase 1 desde Python, sin envoltorio Bash.

No monta el clúster: exige que ya esté levantado según `docs/despliegue.md`. Sólo se necesita el venv
de desarrollo; este fichero no importa Ray.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

from f1_common import check_cluster, sh

ROOT = Path(__file__).resolve().parent
DEFAULT_OUT = ROOT / "out"
SCRIPTS = {
    "fault": "f1_fault.py",
    "idempotency": "f1_idempotency.py",
    "worker-death": "f1_worker_death.py",
}


def run(name: str, out: Path, count: int) -> None:
    cmd = [sys.executable, str(ROOT / SCRIPTS[name]), "--out", str(out)]
    if name == "fault":
        cmd += ["--count", str(count)]
    try:
        subprocess.run(cmd, check=True)
    except subprocess.CalledProcessError as exc:
        raise SystemExit(f"Falló {SCRIPTS[name]} con código {exc.returncode}") from exc


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--only",
        choices=("all", *SCRIPTS),
        default="all",
        help="experimento a ejecutar; por defecto, todos",
    )
    parser.add_argument(
        "--count", type=int, default=100, help="follows concurrentes en `fault` (por defecto, 100)"
    )
    parser.add_argument(
        "--out", type=Path, default=DEFAULT_OUT, help="carpeta de informes; se sobrescriben"
    )
    args = parser.parse_args()

    selected = list(SCRIPTS) if args.only == "all" else [args.only]
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    print(f"Informes en {out} (se sobrescribirán)", flush=True)

    check_cluster()
    for index, name in enumerate(selected):
        run(name, out, args.count)
        if name == "fault" and index < len(selected) - 1:
            # `fault` asesina el actor: los experimentos siguientes necesitan un gateway nuevo.
            sh("docker restart gateway-b >/dev/null")
            time.sleep(10)
            check_cluster()

    print("Listo. Resúmenes:")
    for report in sorted(out.glob("*/report.md")):
        print(report)


if __name__ == "__main__":
    main()
