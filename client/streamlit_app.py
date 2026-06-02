"""Cliente Streamlit minimo para el estimator multi-turno con adjuntos.

Levantar con:
    uv run streamlit run client/streamlit_app.py

Configurable por entorno:
    ESTIMATOR_API_BASE (default: http://localhost:8000)
"""
from __future__ import annotations

import os

import httpx
import streamlit as st

API_BASE = os.environ.get("ESTIMATOR_API_BASE", "http://localhost:8000")
TIMEOUT = httpx.Timeout(120.0)


st.set_page_config(page_title="Estimador CAG", layout="wide")
st.title("Estimador CAG - conversacion con memoria")


def _create_session() -> str:
    resp = httpx.post(f"{API_BASE}/sessions", timeout=TIMEOUT)
    resp.raise_for_status()
    return resp.json()["session_id"]


def _ensure_session() -> None:
    if "session_id" not in st.session_state:
        st.session_state.session_id = _create_session()
        st.session_state.turns = []
        st.session_state.project_metadata = {}


def _reset_session() -> None:
    for key in ("session_id", "turns", "project_metadata"):
        st.session_state.pop(key, None)
    _ensure_session()


_ensure_session()

left, right = st.columns([3, 1])

with right:
    st.subheader("Sesion")
    st.code(st.session_state.session_id, language="text")
    if st.button("Nueva conversacion", use_container_width=True):
        _reset_session()
        st.rerun()

    st.subheader("project_metadata")
    if st.session_state.project_metadata:
        st.json(st.session_state.project_metadata)
    else:
        st.caption("(vacio - aun sin hechos confirmados)")

with left:
    st.subheader("Historial")
    for turn in st.session_state.turns:
        with st.chat_message("user"):
            st.markdown(turn["user"])
        with st.chat_message("assistant"):
            st.markdown(turn["assistant"])
        if turn.get("attachments"):
            st.caption("Adjuntos: " + ", ".join(turn["attachments"]))

    st.divider()
    st.subheader("Nuevo turno")
    transcript = st.text_area(
        "Transcripcion o mensaje del cliente",
        height=140,
        key="transcript_input",
    )
    uploads = st.file_uploader(
        "Adjuntos (PDF / DOCX)",
        type=["pdf", "docx"],
        accept_multiple_files=True,
        key="uploads_input",
    )
    if st.button("Enviar", type="primary"):
        if not transcript.strip():
            st.warning("Escribe una transcripcion antes de enviar.")
        else:
            files = []
            for up in uploads or []:
                files.append(("attachments", (up.name, up.getvalue(), up.type)))
            data = {"transcript": transcript}
            try:
                with st.spinner("Generando estimacion..."):
                    resp = httpx.post(
                        f"{API_BASE}/sessions/{st.session_state.session_id}/estimate",
                        data=data,
                        files=files or None,
                        timeout=TIMEOUT,
                    )
                resp.raise_for_status()
                body = resp.json()
                st.session_state.turns.append(
                    {
                        "user": transcript,
                        "assistant": body["estimation"],
                        "attachments": body.get("attachments_processed", []),
                    }
                )
                st.session_state.project_metadata = body["project_metadata"]
                st.rerun()
            except httpx.HTTPStatusError as exc:
                st.error(f"Error {exc.response.status_code}: {exc.response.text}")
            except httpx.HTTPError as exc:
                st.error(f"Error de red: {exc}")
