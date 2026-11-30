"""Lettura e pulizia del ricettario dell'Artusi (Project Gutenberg 59047)."""

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

FONTE = (
    "Pellegrino Artusi, La scienza in cucina e l'arte di mangiar bene (1891), "
    "Project Gutenberg n. 59047"
)

_NOMI = (
    "Brodi, gelatina e sughi",
    "Minestre in brodo",
    "Minestre asciutte e di magro",
    "Principii",
    "Salse",
    "Uova",
    "Paste e pastelle",
    "Ripieni",
    "Fritti",
    "Lesso",
    "Tramessi",
    "Umidi",
    "Rifreddi",
    "Erbaggi e legumi",
    "Piatti di pesce",
    "Arrosti",
    "Pasticceria",
    "Torte e dolci al cucchiaio",
    "Siroppi",
    "Conserve",
    "Liquori",
    "Gelati",
    "Cose diverse",
)

# (riga maiuscola del testo, nome leggibile dell'indice del libro)
CHAPTERS: tuple[tuple[str, str], ...] = tuple((n.upper(), n) for n in _NOMI)

# Capitolo padre con sola introduzione: riga maiuscola -> nome leggibile.
PARENT_INTROS: dict[str, str] = {"MINESTRE": "Minestre"}

_START = "*** START OF THE PROJECT GUTENBERG EBOOK"
_RICETTA = re.compile(r"^(\d+)\. (\S.*)$")
_SEPARATORE = re.compile(r"^[\s—\-.]+$")
_ILLUSTRAZIONE = re.compile(r"\[Illustrazione:[^\]]*\]")
_RICHIAMO_NOTA = re.compile(r"\[\d+\]")


class CorpusError(Exception):
    """Corpus assente o non conforme alle attese."""


@dataclass(frozen=True)
class Paragraph:
    testo: str
    elenco: bool = False
    dosi: bool = False


@dataclass(frozen=True)
class Document:
    tipo: str
    documento_id: str
    numero: int | None
    titolo: str
    capitolo: str | None
    paragrafi: tuple[Paragraph, ...]


def _senza_accenti(value: str) -> str:
    scomposto = unicodedata.normalize("NFD", value)
    return "".join(c for c in scomposto if not unicodedata.combining(c))


def chapter_slug(name: str) -> str:
    base = _senza_accenti(name).lower()
    return re.sub(r"[^a-z0-9]+", "-", base).strip("-")


def normalize_chapter(value: str, chapters=CHAPTERS) -> str:
    chiave = _senza_accenti(value).strip().casefold()
    for _, nome in chapters:
        if _senza_accenti(nome).casefold() == chiave:
            return nome
    validi = ", ".join(nome for _, nome in chapters)
    raise ValueError(f"Capitolo sconosciuto: '{value}'. Valori validi: {validi}.")


def _indent(riga: str) -> int:
    return len(riga) - len(riga.lstrip(" "))


def _paragrafo(righe: list[str]) -> Paragraph:
    if all(r.startswith(" ") for r in righe):
        voci: list[str] = []
        dosi = _indent(righe[0]) == 2
        for r in righe:
            testo = re.sub(r" {2,}", " ", r.strip())
            if dosi and _indent(r) >= 4 and voci:
                voci[-1] += " " + testo
            else:
                voci.append(testo)
        return Paragraph("\n".join(voci), elenco=True, dosi=dosi)
    unito = " ".join(r.strip() for r in righe)
    return Paragraph(re.sub(r" {2,}", " ", unito))


def _pulisci(righe: list[str]) -> tuple[Paragraph, ...]:
    paragrafi: list[Paragraph] = []
    corrente: list[str] = []
    for riga in righe:
        riga = _RICHIAMO_NOTA.sub("", riga.rstrip().replace("_", ""))
        if riga and _SEPARATORE.match(riga):
            continue
        if riga:
            corrente.append(riga)
        elif corrente:
            paragrafi.append(_paragrafo(corrente))
            corrente = []
    if corrente:
        paragrafi.append(_paragrafo(corrente))
    return tuple(p for p in paragrafi if not _ILLUSTRAZIONE.fullmatch(p.testo.replace("\n", " ")))


def _regione(righe: list[str], expected_recipes: int) -> list[str]:
    inizio = next((i for i, r in enumerate(righe) if r.startswith(_START)), None)
    if inizio is None:
        raise CorpusError(f"Marcatore '{_START}' non trovato nel corpus.")
    try:
        ricette = righe.index("RICETTE", inizio + 1)
    except ValueError:
        raise CorpusError("Riga 'RICETTE' non trovata dopo il marcatore START.") from None
    atteso = 1
    for i in range(ricette + 1, len(righe)):
        m = _RICETTA.match(righe[i])
        if m and int(m.group(1)) == atteso and atteso <= expected_recipes:
            atteso += 1
        elif righe[i] == "APPENDICE" and atteso > expected_recipes:
            return righe[ricette + 1 : i]
    if atteso <= expected_recipes:
        raise CorpusError(
            f"Ricetta {atteso} mancante: le ricette devono essere 1…{expected_recipes} in ordine."
        )
    raise CorpusError("Riga 'APPENDICE' non trovata dopo l'ultima ricetta.")


def parse_corpus(
    text: str,
    chapters=CHAPTERS,
    parent_intros=PARENT_INTROS,
    expected_recipes: int = 790,
) -> list[Document]:
    regione = _regione(text.split("\n"), expected_recipes)
    maiuscole = dict(chapters)
    for riga, nome in chapters:
        volte = regione.count(riga)
        if volte != 1:
            raise CorpusError(
                f"Capitolo '{nome}' ({riga}) trovato {volte} volte: deve comparire una sola volta."
            )

    documenti: list[Document] = []
    corrente: dict | None = None
    capitolo: str | None = None
    atteso = 1

    def chiudi() -> None:
        if corrente is None:
            return
        paragrafi = _pulisci(corrente["righe"])
        if corrente["tipo"] == "introduzione" and not paragrafi:
            return
        documenti.append(
            Document(
                tipo=corrente["tipo"],
                documento_id=corrente["id"],
                numero=corrente["numero"],
                titolo=corrente["titolo"],
                capitolo=corrente["capitolo"],
                paragrafi=paragrafi,
            )
        )

    for riga in regione:
        if riga in maiuscole or riga in parent_intros:
            chiudi()
            if riga in maiuscole:
                nome, capitolo = maiuscole[riga], maiuscole[riga]
                cap_doc = nome
            else:
                nome, capitolo, cap_doc = parent_intros[riga], None, None
            corrente = {
                "tipo": "introduzione",
                "id": f"intro-{chapter_slug(nome)}",
                "numero": None,
                "titolo": f"Introduzione: {nome}",
                "capitolo": cap_doc,
                "righe": [],
            }
            continue
        m = _RICETTA.match(riga)
        if m and int(m.group(1)) == atteso:
            chiudi()
            corrente = {
                "tipo": "ricetta",
                "id": f"ricetta-{atteso:03d}",
                "numero": atteso,
                "titolo": m.group(2).strip(),
                "capitolo": capitolo,
                "righe": [],
            }
            atteso += 1
            continue
        if corrente is not None:
            corrente["righe"].append(riga)
    chiudi()
    return documenti


def load_corpus(path: Path, **opzioni) -> list[Document]:
    path = Path(path)
    try:
        testo = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise CorpusError(
            f"Corpus non trovato: {path}. Copia il ricettario in data/artusi.txt (vedi README)."
        ) from None
    testo = testo.replace("\r\n", "\n").replace("\r", "\n")
    return parse_corpus(testo, **opzioni)
