"""Ricerche nel ricettario lato host: controllo delle citazioni del turno e compattazione delle ricerche vecchie."""

import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass

from langchain_core.messages import AIMessage, AnyMessage, ToolMessage

from assistant.reviewer import last_question_index

SEARCH_TOOL = "search_documents"
log = logging.getLogger("assistant.citations")

_BRACKETS = re.compile(r"\[([^\[\]]*)\](?!\()")
_CITATION = re.compile(r"\d+\.\d+|intro-[a-z0-9-]+\.\d+")


@dataclass(frozen=True)
class CitationReport:
    ricerche: int
    ricevuti: frozenset[str]
    citati: tuple[str, ...]
    verificate: tuple[str, ...]
    sconosciute: tuple[str, ...]


def find_citations(text: str) -> tuple[str, ...]:
    """Id citati tra parentesi quadre (anche più id separati da virgola o punto e virgola), senza duplicati."""
    found: dict[str, None] = {}
    for match in _BRACKETS.finditer(text):
        for item in re.split(r"[,;]", match.group(1)):
            item = item.strip()
            if _CITATION.fullmatch(item):
                found[item] = None
    return tuple(found)


def _passage_ids(message: ToolMessage) -> list[str]:
    """Id dei passaggi nell'ordine della ricerca; vuoto per errori e JSON non validi."""
    if message.status == "error" or not isinstance(message.content, str):
        return []
    try:
        passages = json.loads(message.content)["passaggi"]
        return list(dict.fromkeys(p["id"] for p in passages if isinstance(p.get("id"), str)))
    except (ValueError, KeyError, TypeError, AttributeError):
        return []


def _received_ids(message: ToolMessage) -> set[str]:
    return set(_passage_ids(message))


def check_citations(messages: list[AnyMessage]) -> CitationReport:
    turn = messages[last_question_index(messages) + 1:]
    searches = sum(1 for m in turn if isinstance(m, AIMessage)
                   for call in m.tool_calls if call["name"] == SEARCH_TOOL)
    received: set[str] = set()
    for m in turn:
        if isinstance(m, ToolMessage) and m.name == SEARCH_TOOL:
            received |= _received_ids(m)
    answer = messages[-1].content if messages else ""
    cited = find_citations(answer) if isinstance(answer, str) else ()
    return CitationReport(
        ricerche=searches,
        ricevuti=frozenset(received),
        citati=cited,
        verificate=tuple(c for c in cited if c in received),
        sconosciute=tuple(c for c in cited if c not in received),
    )


def _compact_text(message: ToolMessage) -> str:
    ids = _passage_ids(message)
    if not ids:
        return "(risultato di una ricerca di un turno precedente: nessun passaggio)"
    return ("(risultato di una ricerca di un turno precedente: passaggi "
            f"{', '.join(ids)}; per una nuova domanda cerca di nuovo)")


def with_compact_searches(messages: list[AnyMessage]) -> list[AnyMessage]:
    """Copia per la chiamata al modello: le ricerche dei turni precedenti diventano una riga con gli id letti."""
    start = last_question_index(messages)
    result, compacted = list(messages), 0
    for i, m in enumerate(messages[:max(start, 0)]):
        if isinstance(m, ToolMessage) and m.name == SEARCH_TOOL:
            result[i] = m.model_copy(update={"content": _compact_text(m)})
            compacted += 1
    if compacted:
        log.debug("[contesto] risultati di %d ricerche precedenti compattati per il modello", compacted)
    return result


def citation_warnings(messages: list[AnyMessage]) -> list[str]:
    report = check_citations(messages)
    if report.ricerche > 0 or report.citati:
        unknown = f" ({', '.join(report.sconosciute)})" if report.sconosciute else ""
        log.info("[citazioni] verificate %d, sconosciute %d%s, ricerche %d",
                 len(report.verificate), len(report.sconosciute), unknown, report.ricerche)
    if not report.sconosciute:
        return []
    refs = ", ".join(f"[{c}]" for c in report.sconosciute)
    if len(report.sconosciute) == 1:
        return [f"⚠ Attenzione: la citazione {refs} non viene dai passaggi trovati nel ricettario."]
    return [f"⚠ Attenzione: le citazioni {refs} non vengono dai passaggi trovati nel ricettario."]


def combine_checks(*checks: Callable[[list[AnyMessage]], list[str]]) -> Callable[[list[AnyMessage]], list[str]]:
    def combined(messages: list[AnyMessage]) -> list[str]:
        return [warning for check in checks for warning in check(messages)]
    return combined
