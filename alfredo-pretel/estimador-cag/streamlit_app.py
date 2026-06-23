"""
Interfaz conversacional Streamlit para el estimador CAG.

Reutiliza el system prompt y los ejemplos del backend FastAPI (mismo CAG)
y llama a Anthropic en streaming. Lanzar con:

    streamlit run streamlit_app.py
"""
from __future__ import annotations

import time

import streamlit as st
from anthropic import Anthropic

from app.config import settings
from app.context.examples import ESTIMATION_EXAMPLES
from app.services.llm_service import _build_system_prompt


def _resolve_api_key() -> str:
    """Carga la API key desde .env (pydantic-settings) o st.secrets."""
    if settings.anthropic_api_key:
        return settings.anthropic_api_key
    try:
        return st.secrets["ANTHROPIC_API_KEY"]
    except (KeyError, FileNotFoundError):
        return ""


def _stream_estimation(client: Anthropic, system_prompt: str, history: list[dict]):
    """
    Generador que cede los tokens del LLM uno a uno y, al terminar, guarda
    métricas en session_state para mostrarlas en el sidebar.
    """
    started_at = time.perf_counter()
    with client.messages.stream(
        model=settings.anthropic_model,
        max_tokens=2048,
        system=system_prompt,
        messages=history,
    ) as stream:
        for text in stream.text_stream:
            yield text
        final = stream.get_final_message()

    st.session_state.last_metrics = {
        "model": final.model,
        "input_tokens": final.usage.input_tokens,
        "output_tokens": final.usage.output_tokens,
        "elapsed_s": round(time.perf_counter() - started_at, 2),
    }


# ---------- Configuración de página ----------
st.set_page_config(page_title="Estimador CAG — Chat", page_icon="💬", layout="wide")
st.title("💬 Estimador CAG")
st.caption(
    "Pega una transcripción de reunión y recibe una estimación de software. "
    "Mismo system prompt y ejemplos que el endpoint `/api/v1/estimations/estimate`."
)

# ---------- Estado de sesión ----------
if "messages" not in st.session_state:
    st.session_state.messages = []
if "last_metrics" not in st.session_state:
    st.session_state.last_metrics = None

system_prompt = _build_system_prompt()
api_key = _resolve_api_key()

# ---------- Sidebar (Nivel 3) ----------
with st.sidebar:
    st.header("Contexto CAG")

    st.subheader("System prompt activo")
    st.text_area(
        label="system_prompt",
        value=system_prompt,
        height=240,
        disabled=True,
        label_visibility="collapsed",
    )

    st.subheader("Ejemplos inyectados")
    for i, ex in enumerate(ESTIMATION_EXAMPLES, start=1):
        with st.expander(f"Ejemplo {i}"):
            st.markdown("**Resumen de reunión**")
            st.write(ex["meeting_summary"])
            st.markdown("**Estimación**")
            st.markdown(ex["estimation"])

    st.subheader("Última llamada")
    metrics = st.session_state.last_metrics
    if metrics is None:
        st.info("Aún no se ha hecho ninguna llamada en esta sesión.")
    else:
        col_a, col_b = st.columns(2)
        col_a.metric("Input tokens", metrics["input_tokens"])
        col_b.metric("Output tokens", metrics["output_tokens"])
        col_a.metric("Tiempo (s)", metrics["elapsed_s"])
        col_b.metric("Modelo", metrics["model"], help=metrics["model"])

    if st.button("🗑️ Limpiar conversación", use_container_width=True):
        st.session_state.messages = []
        st.session_state.last_metrics = None
        st.rerun()

# ---------- Validación de API key ----------
if not api_key:
    st.error(
        "Falta `ANTHROPIC_API_KEY`. Define la variable en `.env` "
        "(ver `.env.example`) o en `.streamlit/secrets.toml`."
    )
    st.stop()

client = Anthropic(api_key=api_key)

# ---------- Render del historial ----------
for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])

# ---------- Input del usuario ----------
user_input = st.chat_input("Pega aquí la transcripción de la reunión…")
if user_input:
    st.session_state.messages.append({"role": "user", "content": user_input})
    with st.chat_message("user"):
        st.markdown(user_input)

    with st.chat_message("assistant"):
        response_text = st.write_stream(
            _stream_estimation(client, system_prompt, st.session_state.messages)
        )

    st.session_state.messages.append({"role": "assistant", "content": response_text})
    st.rerun()
