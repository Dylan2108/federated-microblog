"""la cola persistente entrega cuando el servidor destino vuelve.

El escenario es el "Hecho cuando" del plan: se tumba server-b, se publica en server-a y, al volver
server-b, la nota llega. Usa docker para parar/arrancar el contenedor; se salta si no hay docker o
si los servidores no están levantados.
"""

import shutil
import subprocess
import time

import httpx
import pytest

from conftest import SERVERS, eventually


def _docker(*args):
    r = subprocess.run(["docker", *args], capture_output=True, text=True)
    return r.returncode == 0, r.stdout + r.stderr


@pytest.fixture(scope="module")
def docker_available():
    if shutil.which("docker") is None:
        pytest.skip("docker no disponible")
    ok, _ = _docker("info")
    if not ok:
        ok, _ = _docker("version")
    if not ok:
        pytest.skip("docker no disponible")


def _wait_health(url, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            r = httpx.get(f"{url}/health", timeout=2)
            if r.status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    raise AssertionError(f"{url} no respondió a tiempo")


def test_note_arrives_after_server_restart(user, docker_available):
    ana = user("a")
    beto = user("b")
    r = beto.http.post(f"/users/{ana.handle}/follow")
    assert r.status_code == 200
    # esperar a que A acepte el follow y a que B procese la aceptación (ambos pasan por la cola)
    eventually(lambda: any(f["username"] == beto.username for f in ana.http.get(f"/users/{ana.username}/followers").json()))
    eventually(lambda: any(u["username"] == ana.username for u in beto.http.get(f"/users/{beto.username}/following").json()))

    ok, out = _docker("stop", "server-b")
    if not ok:
        pytest.skip(f"no se pudo parar server-b: {out}")
    try:
        note = ana.post("llega cuando vuelvas")
        # confirmamos que A aceptó la publicación localmente
        assert ana.home() == ["llega cuando vuelvas"]
    finally:
        ok2, out2 = _docker("start", "server-b")
        assert ok2, out2
    _wait_health(SERVERS["b"])

    eventually(lambda: note["content"] in beto.home(), timeout=30)
