import json
import logging

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import StructuredTool

from assistant.citations import (SEARCH_TOOL, check_citations, citation_warnings, combine_checks,
                                 find_citations, with_compact_searches)
from assistant.graph import build_graph
from assistant.notes import check_note_claims
from assistant.reviewer import feedback_message
from tests.fakes import FakeToolModel, fake, tool_call

LOGGER = "assistant.citations"


def passages(*ids):
    return json.dumps({"modalita": "base", "query_usate": ["q"], "passaggi": [{"id": i} for i in ids], "nota": ""})


def search(call_id="c1"):
    return tool_call({"query": "q"}, call_id, name=SEARCH_TOOL)


def result(*ids, call_id="c1"):
    return ToolMessage(passages(*ids), name=SEARCH_TOOL, tool_call_id=call_id)


def turn(answer, *ids):
    return [HumanMessage("Come si fa?"), search(), result(*ids), AIMessage(answer)]


def warning_of(*ids):
    if len(ids) == 1:
        return f"⚠ Attenzione: la citazione [{ids[0]}] non viene dai passaggi trovati nel ricettario."
    elenco = ", ".join(f"[{i}]" for i in ids)
    return f"⚠ Attenzione: le citazioni {elenco} non vengono dai passaggi trovati nel ricettario."


def test_citazione_valida(caplog):
    msgs = turn("Si fa così [89.0]", "89.0", "89.1")
    with caplog.at_level(logging.INFO, logger=LOGGER):
        assert citation_warnings(msgs) == []
    report = check_citations(msgs)
    assert report.verificate == ("89.0",) and report.ricerche == 1
    assert "verificate 1, sconosciute 0" in caplog.text and "ricerche 1" in caplog.text


def test_citazione_sconosciuta():
    assert citation_warnings(turn("Si fa così [89.9]", "89.0")) == [warning_of("89.9")]


def test_piu_sconosciute():
    assert citation_warnings(turn("Così [89.9] e [12.0]", "89.0")) == [warning_of("89.9", "12.0")]


def test_nessuna_citazione(caplog):
    with caplog.at_level(logging.INFO, logger=LOGGER):
        assert citation_warnings(turn("Non l'ho trovato nel ricettario.", "89.0")) == []
    assert "[citazioni]" in caplog.text and "ricerche 1" in caplog.text


def test_citazioni_formati():
    assert find_citations("a [ 89.0 ] b") == ("89.0",)
    assert find_citations("[89.0, 89.1]") == ("89.0", "89.1")
    assert find_citations("[89.0; 89.1]") == ("89.0", "89.1")
    assert find_citations("[intro-piatti-di-pesce.0]") == ("intro-piatti-di-pesce.0",)
    assert find_citations("[89.0] e ancora [89.0]") == ("89.0",)


def test_parentesi_non_citazioni(caplog):
    text = "Vedi [nota], [1] e [testo](http://x)"
    assert find_citations(text) == ()
    msgs = [HumanMessage("ciao"), AIMessage(text)]
    with caplog.at_level(logging.INFO, logger=LOGGER):
        assert citation_warnings(msgs) == []
    assert caplog.text == ""


def test_turno_precedente_non_vale():
    msgs = [HumanMessage("prima"), search(), result("89.0"), AIMessage("ok [89.0]"),
            HumanMessage("ancora"), AIMessage("Come prima [89.0]")]
    report = check_citations(msgs)
    assert report.sconosciute == ("89.0",) and report.ricerche == 0
    assert citation_warnings(msgs) == [warning_of("89.0")]


def test_ricerche_accumulate():
    msgs = [HumanMessage("Come si fa?"), search("c1"), result("89.0", call_id="c1"),
            feedback_message("cerca meglio"),
            search("c2"), result("12.0", call_id="c2"), AIMessage("Così [89.0, 12.0]")]
    report = check_citations(msgs)
    assert report.ricerche == 2 and report.ricevuti == frozenset({"89.0", "12.0"})
    assert report.sconosciute == ()


def test_ricerca_fallita_citazione_sconosciuta():
    err = ToolMessage("Ricerca non disponibile: Qdrant spento.", name=SEARCH_TOOL, tool_call_id="c1",
                      status="error")
    msgs = [HumanMessage("Come si fa?"), search(), err, AIMessage("Così [89.0]")]
    report = check_citations(msgs)
    assert report.ricevuti == frozenset() and report.sconosciute == ("89.0",)
    assert citation_warnings(msgs) == [warning_of("89.0")]


def test_json_non_valido_ignorato():
    msgs = [HumanMessage("x"), search(), ToolMessage("non json", name=SEARCH_TOOL, tool_call_id="c1"),
            AIMessage("[89.0]")]
    assert check_citations(msgs).ricevuti == frozenset()


def test_combine_checks():
    combined = combine_checks(lambda m: ["a"], lambda m: [], lambda m: ["b", "c"])
    assert combined([]) == ["a", "b", "c"]


def search_tool():
    def run(query: str) -> str:
        return passages("89.0", "89.1")
    return StructuredTool.from_function(run, name=SEARCH_TOOL, description="Cerca nel ricettario.")


def run_graph(answer):
    model = fake(search("c1"), AIMessage(answer))
    graph = build_graph(model, [search_tool()], max_steps=5,
                        answer_check=combine_checks(check_note_claims, citation_warnings))
    return graph.invoke({"messages": [SystemMessage("s"), HumanMessage("Come si fa?")], "steps": 0})


def test_grafo_citazione_verificata():
    assert run_graph("Così [89.0]")["messages"][-1].content == "Così [89.0]"


def test_grafo_citazione_sconosciuta():
    assert run_graph("Così [12.0]")["messages"][-1].content.endswith(warning_of("12.0"))


def test_grafo_senza_citazioni():
    assert run_graph("Non c'è.")["messages"][-1].content == "Non c'è."


def test_grafo_avvisi_note_e_citazioni():
    from assistant.notes import SAVE_WARNING
    risposta = "Nota salvata. Vedi [12.0]"
    out = run_graph(risposta)["messages"][-1].content
    assert out == risposta + chr(10) * 2 + SAVE_WARNING + chr(10) + warning_of("12.0")


OLD = "(risultato di una ricerca di un turno precedente: passaggi {}; per una nuova domanda cerca di nuovo)"
EMPTY = "(risultato di una ricerca di un turno precedente: nessun passaggio)"


def two_turns():
    return [SystemMessage("s"), HumanMessage("prima"), search("c1"), result("89.0", "89.1", call_id="c1"),
            AIMessage("ok [89.0]"), HumanMessage("seconda"), search("c2"), result("12.0", call_id="c2")]


def test_compatta_ricerche_precedenti(caplog):
    msgs = two_turns()
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        out = with_compact_searches(msgs)
    assert out[3].content == OLD.format("89.0, 89.1")
    assert (out[3].tool_call_id, out[3].name, out[3].status) == ("c1", SEARCH_TOOL, "success")
    assert out[7].content == msgs[7].content  # turno corrente intero
    assert msgs[3].content == passages("89.0", "89.1")  # originale invariato
    assert [type(m) for m in out] == [type(m) for m in msgs]
    assert "[contesto] risultati di 1 ricerche precedenti compattati per il modello" in caplog.text


def test_compatta_errore_e_json_non_valido():
    err = ToolMessage("Errore: Qdrant spento.", name=SEARCH_TOOL, tool_call_id="c1", status="error")
    bad = ToolMessage("non json", name=SEARCH_TOOL, tool_call_id="c2")
    msgs = [HumanMessage("prima"), search("c1"), err, search("c2"), bad, AIMessage("niente"), HumanMessage("ora")]
    out = with_compact_searches(msgs)
    assert out[2].content == EMPTY and out[2].status == "error"
    assert out[4].content == EMPTY


def test_compatta_solo_ricerca(caplog):
    clock_result = ToolMessage("Europe/Rome: 14:32", name="get_current_time", tool_call_id="t1")
    msgs = [HumanMessage("prima"), tool_call({}, "t1"), clock_result, AIMessage("14:32"), HumanMessage("ora")]
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        assert with_compact_searches(msgs) == msgs
    assert "[contesto]" not in caplog.text


def test_compatta_turno_con_revisore_intero():
    msgs = [HumanMessage("Come si fa?"), search("c1"), result("89.0", call_id="c1"),
            AIMessage("bozza"), feedback_message("cerca meglio"), search("c2"), result("12.0", call_id="c2")]
    assert with_compact_searches(msgs) == msgs


def test_grafo_modello_riceve_ricerche_compattate():
    seen = []

    class Recording(FakeToolModel):
        def _generate(self, messages, *args, **kwargs):
            seen.append(list(messages))
            return super()._generate(messages, *args, **kwargs)

    history = two_turns()[:5]
    model = Recording(messages=iter([search("c2"), AIMessage("Così [89.0]")]))
    graph = build_graph(model, [search_tool()], max_steps=5)
    out = graph.invoke({"messages": [*history, HumanMessage("seconda")], "steps": 0})
    assert seen[0][3].content == OLD.format("89.0, 89.1")
    assert seen[1][3].content == OLD.format("89.0, 89.1")
    assert seen[1][-1].content == passages("89.0", "89.1")  # ricerca del turno, intera
    assert out["messages"][3].content == passages("89.0", "89.1")  # stato invariato
