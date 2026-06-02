"""Runner del stress test.

Orquesta `scenarios x attachment_sizes x repeats x turns`, ataca un
servidor FastAPI por HTTP (uvicorn corriendo en local) o, si no se pasa
`--http`, levanta un cliente in-process con `httpx.ASGITransport`.

Lectura de `turn_observed`: el endpoint `POST /sessions/{id}/estimate`
devuelve el evento agregado en la respuesta JSON. No hace falta parsear
stdout/logs. Justificacion: simplifica el runner y desacopla el test de
la configuracion de logging del servidor.

Salida: CSV con una fila por turno. Columnas:

    scenario, attachment_size_kb, repeat, turn_index,
    enriched_transcript_chars, attachments_total_chars,
    messages_in_window, anchors_count, summary_chars,
    tokens_in, tokens_out, cost_usd, latency_ms,
    cache_hit_kind, last_resolved_tier,
    latency_budget_pass, cost_budget_pass, memory_drift_score,
    cumulative_cost_usd

Uso:

    uv run python -m evals.stress.run --http http://localhost:8000 \\
        --scenarios growing,pivot,contradiction \\
        --attachment-sizes 0,5,20,50,100 \\
        --repeats 3 \\
        --output evals/stress/results.csv
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import time
from pathlib import Path
from typing import Any

import httpx

from evals.stress.fixtures.build_pdfs import build_all
from evals.stress.metrics import evaluate_turn_metrics
from evals.stress.scenarios import SCENARIOS, Scenario

# Presupuestos por defecto del stress test. Convencion: SLA orientativo
# para un servicio interactivo y un coste razonable por turno con Haiku.
DEFAULT_LATENCY_BUDGET_MS = 6000
DEFAULT_COST_BUDGET_USD = 0.02

CSV_COLUMNS = [
    "scenario",
    "attachment_size_kb",
    "repeat",
    "turn_index",
    "enriched_transcript_chars",
    "attachments_total_chars",
    "messages_in_window",
    "anchors_count",
    "summary_chars",
    "tokens_in",
    "tokens_out",
    "cost_usd",
    "cumulative_cost_usd",
    "latency_ms",
    "cache_hit_kind",
    "last_resolved_tier",
    "latency_budget_pass",
    "cost_budget_pass",
    "memory_drift_score",
]


async def _make_client(http_base: str | None) -> httpx.AsyncClient:
    if http_base:
        return httpx.AsyncClient(
            base_url=http_base, timeout=httpx.Timeout(120.0)
        )
    # In-process: levantamos la app FastAPI sobre ASGITransport.
    from app.main import app
    transport = httpx.ASGITransport(app=app)
    return httpx.AsyncClient(
        transport=transport,
        base_url="http://stress.local",
        timeout=httpx.Timeout(120.0),
    )


def _attachment_path(pdf_dir: Path, kb: int) -> Path | None:
    if kb == 0:
        return None
    return pdf_dir / f"attach_{kb}kb.pdf"


async def _run_scenario(
    *,
    client: httpx.AsyncClient,
    scenario: Scenario,
    attachment_size_kb: int,
    pdf_dir: Path,
    repeat: int,
    latency_budget_ms: int,
    cost_budget_usd: float,
    writer: csv.DictWriter,
) -> None:
    # 1. Crear sesion.
    resp = await client.post("/sessions")
    resp.raise_for_status()
    session_id = resp.json()["session_id"]

    cumulative_cost = 0.0
    accumulated_facts: list[str] = []

    pdf_path = _attachment_path(pdf_dir, attachment_size_kb)

    for turn in scenario.turns:
        # 2. Prepara request. Solo adjuntamos PDF en el primer turno: el
        #    objetivo es medir el impacto de un adjunto grande, no
        #    multiplicarlo a lo largo de toda la conversacion.
        data = {"transcript": turn.transcript}
        files: list[tuple[str, tuple[str, bytes, str]]] | None = None
        if pdf_path and turn.index == 1:
            files = [
                (
                    "attachments",
                    (
                        pdf_path.name,
                        pdf_path.read_bytes(),
                        "application/pdf",
                    ),
                )
            ]

        # 3. Estimacion.
        r = await client.post(
            f"/sessions/{session_id}/estimate",
            data=data,
            files=files,
        )
        r.raise_for_status()
        body = r.json()
        observation = body["turn_observed"]

        # 4. Snapshot para metric de drift.
        snap = await client.get(f"/sessions/{session_id}")
        snap.raise_for_status()
        snapshot = snap.json()

        # 5. Acumular facts que el sistema deberia mantener.
        accumulated_facts.extend(turn.facts)

        # 6. Evaluar metricas (drift contra facts acumulados).
        metric_results = evaluate_turn_metrics(
            observation=observation,
            snapshot=snapshot,
            expected_facts=accumulated_facts,
            latency_budget_ms=latency_budget_ms,
            cost_budget_usd=cost_budget_usd,
        )

        cumulative_cost += float(observation["cost_usd"])

        writer.writerow(
            {
                "scenario": scenario.name,
                "attachment_size_kb": attachment_size_kb,
                "repeat": repeat,
                "turn_index": observation["turn_index"],
                "enriched_transcript_chars": observation["enriched_transcript_chars"],
                "attachments_total_chars": observation["attachments_total_chars"],
                "messages_in_window": observation["messages_in_window"],
                "anchors_count": observation["anchors_count"],
                "summary_chars": observation["summary_chars"],
                "tokens_in": observation["tokens_in"],
                "tokens_out": observation["tokens_out"],
                "cost_usd": observation["cost_usd"],
                "cumulative_cost_usd": round(cumulative_cost, 8),
                "latency_ms": observation["latency_ms"],
                "cache_hit_kind": observation["cache_hit_kind"],
                "last_resolved_tier": observation["last_resolved_tier"],
                "latency_budget_pass": int(metric_results["latency_budget"].passed),
                "cost_budget_pass": int(metric_results["cost_budget"].passed),
                "memory_drift_score": round(metric_results["memory_drift"].score, 4),
            }
        )


async def main_async(args: argparse.Namespace) -> int:
    scenarios = [SCENARIOS[name] for name in args.scenarios.split(",")]
    attachment_sizes = [int(s) for s in args.attachment_sizes.split(",")]

    # Pre-construye PDFs si hace falta.
    needs_pdf = any(s > 0 for s in attachment_sizes)
    pdf_dir = Path(__file__).resolve().parent / "fixtures" / "pdfs"
    if needs_pdf:
        build_all(pdf_dir)

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    rows_written = 0

    async with await _make_client(args.http) as client:
        with output_path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=CSV_COLUMNS)
            writer.writeheader()

            for scenario in scenarios:
                # Limita el numero de turnos por escenario si se pide.
                if args.max_turns:
                    scenario = Scenario(
                        name=scenario.name,
                        description=scenario.description,
                        turns=scenario.turns[: args.max_turns],
                    )
                for size in attachment_sizes:
                    for repeat in range(args.repeats):
                        print(
                            f"[stress] scenario={scenario.name} size={size}KB "
                            f"repeat={repeat+1}/{args.repeats}"
                        )
                        try:
                            await _run_scenario(
                                client=client,
                                scenario=scenario,
                                attachment_size_kb=size,
                                pdf_dir=pdf_dir,
                                repeat=repeat,
                                latency_budget_ms=args.latency_budget_ms,
                                cost_budget_usd=args.cost_budget_usd,
                                writer=writer,
                            )
                            rows_written += len(scenario.turns)
                        except httpx.HTTPStatusError as exc:
                            print(
                                f"[stress] HTTP error: {exc.response.status_code} "
                                f"{exc.response.text[:200]}"
                            )
                            raise

    elapsed = time.perf_counter() - started
    print(
        f"[stress] done in {elapsed:.1f}s, rows={rows_written}, output={output_path}"
    )
    return 0


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--http", default=None,
                        help="Base URL del servicio (omite para in-process ASGI).")
    parser.add_argument("--scenarios", default="growing,pivot,contradiction")
    parser.add_argument("--attachment-sizes", default="0,5,20,50,100")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--max-turns", type=int, default=0,
                        help="Recorta los escenarios a N turnos (0 = sin limite).")
    parser.add_argument("--latency-budget-ms", type=int, default=DEFAULT_LATENCY_BUDGET_MS)
    parser.add_argument("--cost-budget-usd", type=float, default=DEFAULT_COST_BUDGET_USD)
    parser.add_argument("--output", default="evals/stress/results.csv")
    args = parser.parse_args()
    code = asyncio.run(main_async(args))
    raise SystemExit(code)


if __name__ == "__main__":
    main()
