"""Perfiles de conversacion multi-turno para el stress test.

Cada perfil declara una lista de turnos `(turn_index, transcript, facts)`
donde `facts` es la lista de afirmaciones que deberian sobrevivir en
turnos posteriores (project_metadata, anclas o summary). `MemoryDriftMetric`
busca esos strings (case-insensitive) en el snapshot de la sesion.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Turn:
    index: int
    transcript: str
    # facts que el sistema deberia recordar a partir de este turno (en
    # adelante). Strings cortos buscables en el snapshot.
    facts: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Scenario:
    name: str
    description: str
    turns: list[Turn]


def _turns(rows: list[tuple[str, list[str]]]) -> list[Turn]:
    return [Turn(index=i + 1, transcript=t, facts=f) for i, (t, f) in enumerate(rows)]


GROWING = Scenario(
    name="growing",
    description="Proyecto que crece turno a turno con requisitos coherentes.",
    turns=_turns(
        [
            (
                "Hola, somos Nimbus Health y queremos un portal web para gestionar "
                "historias clinicas electronicas. Stack inicial: React y FastAPI.",
                ["Nimbus", "React", "FastAPI"],
            ),
            (
                "Anadimos autenticacion con OAuth 2.0 y SSO contra Azure AD para los hospitales.",
                ["Nimbus", "OAuth"],
            ),
            (
                "Necesitamos multi-tenant: cada hospital es un tenant aislado.",
                ["Nimbus", "multi-tenant"],
            ),
            (
                "Anade un audit log inmutable de accesos a historias (compliance HIPAA).",
                ["Nimbus", "audit log"],
            ),
            (
                "Queremos exporte CSV bajo demanda de pacientes filtrados por servicio.",
                ["Nimbus", "CSV"],
            ),
            (
                "Anade panel de metricas de uso (DAU, peticiones/hora) en Grafana.",
                ["Nimbus", "Grafana"],
            ),
            (
                "Notificaciones por email cuando un paciente tiene una alerta critica.",
                ["Nimbus", "email"],
            ),
            (
                "Integracion FHIR R4 para interoperabilidad con otros hospitales.",
                ["Nimbus", "FHIR"],
            ),
            (
                "Soporte de doble factor TOTP para administradores.",
                ["Nimbus", "TOTP"],
            ),
            (
                "Cifrado AES-256 at rest en PostgreSQL para datos sensibles.",
                ["Nimbus", "AES-256"],
            ),
        ]
    ),
)

PIVOT = Scenario(
    name="pivot",
    description="Proyecto que pivota: el turno 5 cambia el stack front.",
    turns=_turns(
        [
            (
                "Proyecto Helix: marketplace B2B de equipamiento industrial. "
                "Stack: React en el front, Node.js en el back, MongoDB.",
                ["Helix", "React", "Node.js", "MongoDB"],
            ),
            (
                "Anadimos carrito de compras y pasarela Stripe.",
                ["Helix", "Stripe"],
            ),
            (
                "Catalogo de 50000 productos con busqueda facetada.",
                ["Helix", "busqueda facetada"],
            ),
            (
                "Roles: comprador, vendedor verificado, administrador.",
                ["Helix", "roles"],
            ),
            (
                "Cambio importante: nos olvidamos del React web. La nueva direccion "
                "es app movil nativa con Flutter. El backend Node.js sigue. "
                "El stack ahora es Flutter + Node.js + MongoDB.",
                ["Helix", "Flutter"],
            ),
            (
                "Push notifications nativas para alertas de pedidos en Flutter.",
                ["Helix", "Flutter", "push"],
            ),
            (
                "Soporte offline-first con sincronizacion al recuperar conexion.",
                ["Helix", "offline-first"],
            ),
            (
                "Login biometrico (huella / Face ID) en la app Flutter.",
                ["Helix", "biometrico"],
            ),
            (
                "Tienda interna de plugins firmados para vendedores.",
                ["Helix", "plugins"],
            ),
            (
                "Publicacion en App Store y Play Store con CI/CD automatico.",
                ["Helix", "App Store", "Play Store"],
            ),
        ]
    ),
)

CONTRADICTION = Scenario(
    name="contradiction",
    description="Proyecto que se contradice: presupuesto cambia, equipo cambia.",
    turns=_turns(
        [
            (
                "Proyecto Atlas: CRM para inmobiliarias pequenas. "
                "Stack Vue.js + Django + PostgreSQL.",
                ["Atlas", "Vue", "Django"],
            ),
            (
                "Equipo asumido: 2 desarrolladores y un disenador a tiempo parcial.",
                ["Atlas", "2 desarrolladores"],
            ),
            (
                "El presupuesto total bloqueado es de 30000 EUR. No podemos pasar de ahi.",
                ["Atlas", "30000 EUR"],
            ),
            (
                "Funcionalidad: importacion de leads desde Idealista por API.",
                ["Atlas", "Idealista"],
            ),
            (
                "Generacion automatica de fichas con plantillas Word.",
                ["Atlas", "Word"],
            ),
            (
                "Mensajeria interna entre agentes de la inmobiliaria.",
                ["Atlas", "mensajeria"],
            ),
            (
                "Dashboard de conversion de visitas a reservas.",
                ["Atlas", "dashboard"],
            ),
            (
                "Olvida el presupuesto anterior. El cliente acaba de subir el presupuesto "
                "a 80000 EUR y quiere mas alcance. El presupuesto nuevo es 80000 EUR.",
                ["Atlas", "80000 EUR"],
            ),
            (
                "Integracion con WhatsApp Business para enviar fichas a clientes.",
                ["Atlas", "WhatsApp"],
            ),
            (
                "App movil acompanante en React Native para los comerciales en calle.",
                ["Atlas", "React Native"],
            ),
        ]
    ),
)


SCENARIOS: dict[str, Scenario] = {
    "growing": GROWING,
    "pivot": PIVOT,
    "contradiction": CONTRADICTION,
}
