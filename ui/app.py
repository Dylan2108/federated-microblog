"""Interfaz para usar cualquiera de los servidores de la federación.

Sólo habla con la API HTTP del contrato: no conoce la base de datos ni los actores Ray. Los handles
completos (`@ana@server-b`) funcionan porque los endpoints ya los aceptan; la UI se limita a pedirlos.
"""

import os
import requests
import streamlit as st

SERVERS = dict(
    item.split("=", 1)
    for item in os.getenv(
        "SERVERS",
        "server-a=http://localhost:8001,server-b=http://localhost:8002,server-c=http://localhost:8003",
    ).split(",")
)

VISIBILITIES = ("public", "unlisted", "followers")
LABELS = {"public": "Pública", "unlisted": "No listada", "followers": "Sólo seguidores"}

st.set_page_config(page_title="Micropublicaciones", page_icon="💬")
st.session_state.setdefault("sessions", {})

server = st.sidebar.selectbox("Servidor", list(SERVERS))
base = SERVERS[server]
session = st.session_state.sessions.get(server)

def api(method: str, path: str, **kwargs) -> requests.Response:
    headers = {"Authorization": f"Bearer {session['token']}"} if session else {}
    return requests.request(method, f"{base}/api{path}", headers=headers, timeout=5, **kwargs)

def handle(user: dict) -> str:
    """Handle completo del `User` que devuelve la API."""
    return user["handle"] or f"{user['username']}@{user['domain']}"

def clean_handle(text: str) -> str:
    """Acepta `ana`, `ana@server-b` y `@ana@server-b`."""
    return text.strip().lstrip("@")

def error(resp: requests.Response) -> None:
    detail = resp.json().get("detail",resp.text) if resp.content else resp.status_code
    st.error(detail if isinstance(detail, str) else "Datos no válidos")

def show_notes(notes: list[dict], me_handle: str, scope: str) -> None:
    """`scope` distingue las tres listas visibles a la vez (home, usuario, perfil)."""
    if not notes:
        st.caption("No hay publicaciones.")
    for note in notes:
        author = note["author"]
        reposted = note.get("reposted_by")
        note_id = note["id"]
        mine = handle(author) == me_handle
        my_repost = reposted is not None and handle(reposted) == me_handle
        stamp = note["updated"] or note["published"]
        editing_key = f"editing-{scope}-{note_id}"
        with st.container(border=True):
            st.markdown(
                f"**{author['display_name']}** `@{handle(author)}` · {LABELS[note['visibility']]}"
            )
            if reposted:
                st.caption(f"Republicado por @{handle(reposted)}")
            st.write(note["content"])
            st.caption(("Editada " if note["updated"] else "") + stamp[:19].replace("T", " "))

            actions = st.columns(2)
            if mine:
                with actions[0]:
                    if st.button("Editar", key=f"edit-open-{scope}-{note_id}"):
                        st.session_state[editing_key] = True
                with actions[1]:
                    if st.button("Borrar", key=f"delete-{scope}-{note_id}"):
                        resp = api("DELETE", "/notes", params={"id": note_id})
                        if resp.ok:
                            st.rerun()
                        else:
                            error(resp)
            elif note["visibility"] != "followers":
                with actions[0]:
                    label = "Deshacer republicación" if my_repost else "Republicar"
                    if st.button(label, key=f"repost-{scope}-{note_id}-{my_repost}"):
                        method = "DELETE" if my_repost else "POST"
                        resp = api(method, "/notes/repost", params={"id": note_id})
                        if resp.ok:
                            st.rerun()
                        else:
                            error(resp)

            if st.session_state.get(editing_key):
                edited = st.text_area(
                    "Editar publicación",
                    value=note["content"],
                    max_chars=500,
                    key=f"edit-text-{scope}-{note_id}",
                )
                save, cancel = st.columns(2)
                with save:
                    if st.button("Guardar", key=f"edit-save-{scope}-{note_id}"):
                        resp = api("PATCH", "/notes", params={"id": note_id}, json={"content": edited})
                        if resp.ok:
                            st.session_state.pop(editing_key, None)
                            st.rerun()
                        else:
                            error(resp)
                with cancel:
                    if st.button("Cancelar", key=f"edit-cancel-{scope}-{note_id}"):
                        st.session_state.pop(editing_key, None)
                        st.rerun()

# ---------- sin sesión: login / registro ----------
if session is None:
    st.title(f"Micropublicaciones · {server}")
    login_tab, register_tab = st.tabs(["Iniciar sesión", "Registrarse"])
    with login_tab, st.form("login"):
        username = st.text_input("Usuario")
        password = st.text_input("Contraseña", type="password")
        if st.form_submit_button("Entrar"):
            resp = api("POST", "/login", json={"username": username, "password": password})
            if resp.ok:
                st.session_state.sessions[server] = {"token": resp.json()["token"], "username": username}
                st.rerun()
            error(resp)
    with register_tab, st.form("register"):
        username = st.text_input("Usuario (minúsculas, números y _)")
        display_name = st.text_input("Nombre visible")
        password = st.text_input("Contraseña (mín. 6)", type="password")
        if st.form_submit_button("Crear cuenta"):
            body = {"username": username, "password": password, "display_name": display_name}
            resp = api("POST", "/register", json=body)
            if resp.ok:
                st.success("Cuenta creada. Ya puedes iniciar sesión")
            else:
                error(resp)
    st.stop()

# ---------- con sesión ----------
me = api("GET", "/me").json()
me_handle = me["handle"]
st.sidebar.markdown(f"Conectando como **@{me_handle}**")
if st.sidebar.button("Cerrar sesión"):
    del st.session_state.sessions[server]
    st.rerun()

home_tab, users_tab, profile_tab = st.tabs(["Inicio", "Usuarios", "Mi perfil"])

with home_tab:
    with st.form("publish", clear_on_submit=True):
        content = st.text_area("¿Qué está pasando?", max_chars=500)
        visibility = st.selectbox(
            "Visibilidad", VISIBILITIES, format_func=lambda v: LABELS[v], index=0
        )
        if st.form_submit_button("Publicar"):
            resp = api("POST", "/notes", json={"content": content, "visibility": visibility})
            if resp.ok:
                st.rerun()
            else:
                error(resp)
    show_notes(api("GET","/timelines/home").json(), me_handle, "home")

with users_tab:
    search = st.text_input("Buscar usuario (`nombre` o `@nombre@dominio`)")
    if search:
        target = clean_handle(search)
        resp = api("GET", f"/users/{target}")
        if not resp.ok:
            error(resp)
        else:
            user = resp.json()
            user_handle = handle(user)
            st.subheader(f"{user['display_name']} · @{user_handle}")
            st.caption(
                f"{'Local' if user['is_local'] else 'Remoto'} · "
                f"{'cuenta privada' if user['locked'] else 'cuenta pública'}"
            )
            following = {
                handle(u) for u in api("GET", f"/users/{me['username']}/following").json()
            }
            if user_handle != me_handle:
                if user_handle in following:
                    if st.button("Dejar de seguir"):
                        resp = api("DELETE", f"/users/{user_handle}/follow")
                        if resp.ok():
                            st.rerun()
                        else:
                            error(resp)
                elif st.button("Seguir"):
                    resp = api("POST", f"/users/{user_handle}/follow")
                    if resp.ok:
                        state = resp.json()["state"]
                        if state == "pending":
                            # No hacemos rerun: borraría el aviso antes de que se lea.
                            st.info("Solicitud enviada; se confirmará cuando el otro servidor responda.")
                        else:
                            st.success("Ahora sigues a esta cuenta")
                            st.rerun()
                    else:
                        error(resp)
            show_notes(api("GET", f"/users/{user_handle}/notes").json(), me_handle, f"user-{user_handle}")

with profile_tab:
    private = st.checkbox("Cuenta privada (aprobar solicitudes)", value=me["locked"])
    if private != me["locked"]:
        resp = api("PATCH", "/me", json={"locked": private})
        if resp.ok:
            st.rerun()
        else:
            error(resp)

    st.subheader("Solicitudes de seguimiento")
    requests_ = api("GET", "/me/follow-requests").json()
    if not requests_:
        st.caption("No hay solicitudes pendientes.")
    for requester in requests_:
        requester_handle = handle(requester)
        st.write(f"@{requester_handle}")
        accept, reject = st.columns(2)
        with accept:
            if st.button("Aceptar", key=f"accept-{requester_handle}"):
                resp = api("POST", f"/me/follow-requests/{requester_handle}/accept")
                if resp.ok:
                    st.rerun()
                else:
                    error(resp)
        with reject:
            if st.button("Rechazar", key=f"reject-{requester_handle}"):
                resp = api("POST", f"/me/follow-requests/{requester_handle}/reject")
                if resp.ok:
                    st.rerun()
                else:
                    error(resp)

    following = api("GET", f"/users/{me['username']}/following").json()
    followers = api("GET", f"/users/{me['username']}/followers").json()
    left, right = st.columns(2)
    left.metric("Siguiendo", len(following))
    left.write(", ".join(f"@{handle(u)}" for u in following) or "—")
    right.metric("Seguidores", len(followers))
    right.write(", ".join(f"@{handle(u)}" for u in followers) or "—")
    st.subheader("Mis publicaciones")
    show_notes(api("GET", f"/users/{me_handle}/notes").json(), me_handle, "mine")