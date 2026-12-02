from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from assistant.router import (REFUSAL, ROUTER_CONTEXT_MESSAGES, ROUTER_INSTRUCTIONS, Route, build_router, router_line,
                              refusal_text, router_context, router_prompt)
from assistant.summarizer import SUMMARY_HEADER


class FakeStructured:
    def __init__(self, owner):
        self.owner = owner

    def invoke(self, messages):
        self.owner.invoked = messages
        return Route(categoria="fuori_ambito", motivo="cucina")


class FakeModel:
    def model_copy(self, update):
        self.update = update
        return self

    def with_structured_output(self, schema, method):
        self.schema = schema
        self.method = method
        return FakeStructured(self)


def test_router_prompt():
    prompt = router_prompt("X")
    assert prompt.startswith(ROUTER_INSTRUCTIONS)
    assert prompt.endswith("X")
    assert prompt == ROUTER_INSTRUCTIONS + "\n\nX"


def test_router_prompt_with_summary():
    assert router_prompt("X", "R") == ROUTER_INSTRUCTIONS + "\n\nX\n\n" + SUMMARY_HEADER + "\nR"
    assert router_prompt("X", "") == router_prompt("X")


def test_router_context_filters_tool_traffic():
    messages = [
        SystemMessage("sistema"),
        HumanMessage("Che ore sono a Roma?"),
        AIMessage("", tool_calls=[{"name": "clock", "args": {}, "id": "1"}]),
        ToolMessage("10:00", tool_call_id="1"),
        AIMessage("Sono le 10."),
        HumanMessage("e a Tokyo?"),
    ]
    assert router_context(messages) == [
        HumanMessage("Che ore sono a Roma?"), AIMessage("Sono le 10."), HumanMessage("e a Tokyo?")]


def test_router_context_keeps_last_messages():
    messages = []
    for i in range(10):
        messages += [HumanMessage(f"d{i}"), AIMessage(f"r{i}")]
    context = router_context(messages)
    assert len(context) == ROUTER_CONTEXT_MESSAGES == 6
    assert context == messages[-6:]


def test_build_router():
    model = FakeModel()
    route = build_router(model, "AMBITO")
    history = [SystemMessage("s"), HumanMessage("Come si fa il tiramisù?")]
    result = route(history)
    assert model.update == {"reasoning_effort": "none"}
    assert model.schema is Route
    assert model.method == "json_schema"
    assert model.invoked == [SystemMessage(router_prompt("AMBITO")), HumanMessage("Come si fa il tiramisù?")]
    assert result == Route(categoria="fuori_ambito", motivo="cucina")


def test_build_router_with_summary():
    model = FakeModel()
    build_router(model, "AMBITO")([HumanMessage("dove vivo?")], "Marco vive a Roma.")
    assert model.invoked == [SystemMessage(router_prompt("AMBITO", "Marco vive a Roma.")), HumanMessage("dove vivo?")]


def test_refusal_text():
    route = Route(categoria="fuori_ambito", motivo="cucina")
    assert refusal_text(route) == REFUSAL.format(motivo="cucina")


def test_route_schema_enum():
    schema = Route.model_json_schema()
    assert schema["properties"]["categoria"]["enum"] == ["conversazione", "fuori_ambito"]


def test_route_reason_is_short_in_schema_only():
    # Il limite va al modello nello schema (meno token da generare); la validazione in Python
    # non lo impone, così un server che lo ignora non fa fallire il router
    schema = Route.model_json_schema()
    assert schema["properties"]["motivo"]["maxLength"] == 160
    assert list(schema["properties"]) == ["categoria", "motivo"]  # la decisione prima del motivo
    assert Route(categoria="conversazione", motivo="x" * 300).motivo == "x" * 300


def test_router_context_never_starts_with_assistant():
    # Alcuni template di chat (Gemma 2/3, Mistral) rifiutano un assistente subito dopo il sistema
    turns = []
    for i in range(4):
        turns += [HumanMessage(f"d{i}"), AIMessage(f"r{i}")]
    context = router_context(turns + [HumanMessage("ultima")])
    assert isinstance(context[0], HumanMessage)
    assert context[-1].content == "ultima"
    assert len(context) <= ROUTER_CONTEXT_MESSAGES


def test_refusal_text_with_blank_reason():
    assert refusal_text(Route(categoria="fuori_ambito", motivo="  ")) == REFUSAL.format(motivo="argomento fuori ambito")


def test_router_instructions_ask_for_short_reason():
    # Il motivo finisce nel testo del rifiuto: deve chiudersi da solo prima del limite dello schema
    assert "al massimo 12 parole" in ROUTER_INSTRUCTIONS


def test_router_line():
    # La decisione del router finisce fra le righe del turno (menù «dettagli» della pagina)
    assert router_line("conversazione", "domanda sull'ora  in\nuna città") == "[router] in ambito: domanda sull'ora in una città"
    assert router_line("fuori_ambito", "ricetta") == "[router] fuori ambito: ricetta"
    assert router_line("conversazione", "") == "[router] in ambito"


def test_ambito_cucina():
    from pathlib import Path
    testo = (Path(__file__).resolve().parent.parent / "config" / "ambito.txt").read_text(encoding="utf-8")
    righe = testo.splitlines()
    assert any("tiramisù" in r and "→ conversazione" in r for r in righe)
    resto = next(r for r in righe if r.startswith("Tutto il resto"))
    assert "cucina" not in resto
    for tema in ("meteo", "geografia", "attualità"):
        assert any("→ fuori_ambito" in r and tema in r for r in righe)
