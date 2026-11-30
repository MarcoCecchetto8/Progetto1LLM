# Lezione 7 — RAG: ingestion e ricerca semantica — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** pipeline di ingestion ripetibile del ricettario dell'Artusi in Qdrant, ricerca semantica con filtri e valutazione riproducibile, più le modifiche A (`contiene_dosi`) e B (titolo nel testo indicizzato).

**Architecture:** nuovo pacchetto `rag/` con funzioni pure (corpus, chunking) e due adattatori sottili (embedder LM Studio, indice Qdrant) sostituibili nei test da un embedder finto e da `QdrantClient(":memory:")`. Tre script: `python -m rag.ingest`, `python -m rag.ricerca`, `python -m rag.valuta`. Qdrant è il quinto servizio di Compose.

**Tech Stack:** Python 3.14, `qdrant-client==1.17.1`, `openai==3.38.0` (già installato come dipendenza di langchain-openai, ora fissato perché lo usiamo direttamente), python-dotenv, pytest; Qdrant `v1.17.1` in Docker; LM Studio con `text-embedding-nomic-embed-text-v1.5`.

**Spec:** `docs/superpowers/specs/2026-11-30-rag-ingestion-design.md` (leggerla prima di ogni task: valori, regole di pulizia, algoritmo di chunking, payload e messaggi stanno lì).

## Global Constraints

- Lavorare solo dentro `Progetto1LLM/`; non leggere, cercare né toccare `lezione-03/`.
- Branch `feature/rag-ingestion` creato da `developer`; Conventional Commits in italiano (`feat(rag): …`, `test(rag): …`, `docs: …`); staging selettivo; mai versionare `.env`, `data/`, `.venv`.
- Codice sincrono, moduli piccoli; messaggi per l'utente in italiano; errori previsti = messaggio chiaro, codice di uscita 1, nessun traceback.
- Nome del modello di embedding solo da `EMBEDDING_MODEL` (mai nel codice).
- Test senza LM Studio né Qdrant: embedder finto e `QdrantClient(":memory:")`.
- Ogni `main` forza UTF-8 su stdout/stderr come `assistant/__main__.py` (`stream.reconfigure(encoding="utf-8")`) e chiama `load_dotenv()`.
- `CHUNK_SIZE` 1200, `CHUNK_OVERLAP` 200, `EMBEDDING_BATCH` 32, `MAX_TOP_K = 10`, k predefinito 5, collezione `ricette`, `QDRANT_URL` `http://127.0.0.1:6335`, `CORPUS_FILE` `data/artusi.txt`, prefissi `search_document: ` e `search_query: `.
- Fonte: `Pellegrino Artusi, La scienza in cucina e l'arte di mangiar bene (1891), Project Gutenberg n. 59047`.
- Suite: `python -m pytest` dalla radice con il venv; controllare l'exit code. Spegnere i servizi locali (8000–8003) prima della suite completa.

## Review Focus

- Ingestion interrotta a metà (Ctrl+C o LM Studio che cade dopo qualche lotto): la riesecuzione completa senza duplicati e senza rifare i lotti già salvati → test `test_ingest_dopo_interruzione` (Task 6).
- LM Studio restituisce per un lotto meno vettori dei testi inviati, o vettori di lunghezze diverse → `EmbeddingError`, nessun punto scritto con vettori sbagliati → test `test_embed_vettori_mancanti` (Task 4).
- Ricerca con Qdrant acceso ma collezione assente (ingestion mai eseguita, o volume perso) → messaggio «esegui python -m rag.ingest», non un errore di Qdrant → test `test_cerca_collezione_assente` (Task 7).
- Nome del capitolo scritto in modo diverso (`"piatti di PESCE"`, `" Erbaggi e legumi "`, `"MINESTRE IN BRODO"`) → riconosciuto; uno inesistente → elenco dei 23 → test `test_normalize_chapter_varianti` (Task 2).
- File del corpus con BOM UTF-8 o salvato con a capo misti → letto lo stesso → test `test_load_corpus_bom_e_crlf` (Task 2).

---

### Task 1: Configurazione, dipendenze e Qdrant in Compose

**Files:**
- Create: `rag/__init__.py`, `rag/config.py`, `tests/test_rag_config.py`
- Modify: `requirements.txt` (aggiungere `openai==3.38.0` e `qdrant-client==1.17.1` con un commento ciascuno), `.env.example` (sezione RAG), `compose.yaml` (servizio `qdrant` e volume `qdrant_data`)

**Interfaces:**
- Produces:
  - `rag.config.RagSettings` (frozen dataclass): `base_url: str`, `timeout: float`, `embedding_model: str`, `qdrant_url: str = "http://127.0.0.1:6335"`, `collection: str = "ricette"`, `corpus_file: str = "data/artusi.txt"`, `chunk_size: int = 1200`, `chunk_overlap: int = 200`, `embedding_batch: int = 32`, `prefix_documento: str = "search_document: "`, `prefix_domanda: str = "search_query: "`, `titolo_nel_testo: bool = False`.
  - `rag.config.load_rag_settings(env: Mapping[str, str]) -> RagSettings`; solleva `assistant.config.ConfigError` (riusata) con il nome della variabile nel messaggio.

- [ ] **Step 1: Test che falliscono** in `tests/test_rag_config.py`:
  - `test_rag_defaults`: con `{"LMSTUDIO_BASE_URL": "http://localhost:1234/v1", "EMBEDDING_MODEL": "text-embedding-nomic-embed-text-v1.5"}` tutti i valori predefiniti sopra; `timeout == 120.0`.
  - `test_rag_missing_required` parametrizzato su `LMSTUDIO_BASE_URL`, `EMBEDDING_MODEL` → `ConfigError` con il nome.
  - `test_rag_invalid` parametrizzato: `CHUNK_SIZE="199"`, `CHUNK_SIZE="abc"`, `CHUNK_OVERLAP="-1"`, `CHUNK_OVERLAP="600"` (con size 1200: deve essere < 600), `EMBEDDING_BATCH="0"`, `RAG_TITOLO_NEL_TESTO="forse"` → `ConfigError` che nomina la variabile.
  - `test_rag_prefissi_vuoti`: `EMBEDDING_PREFIX_DOCUMENTO=""` e `EMBEDDING_PREFIX_DOMANDA=""` presenti → prefissi `""` (variabile presente ma vuota = nessun prefisso; assente = predefinito; il valore non si accorcia con `strip`).
  - `test_rag_titolo_nel_testo`: `"true"`/`"false"` (anche maiuscole) → bool.
- [ ] **Step 2:** `python -m pytest tests/test_rag_config.py -v` → FAIL (modulo mancante).
- [ ] **Step 3: Implementare `rag/config.py`** nello stile di `assistant/config.py` (helper locali, non importare le funzioni private di quel modulo). `LMSTUDIO_TIMEOUT` letto con lo stesso default 120.
- [ ] **Step 4:** stesso comando → PASS.
- [ ] **Step 5: Dipendenze e Compose.** `requirements.txt`: `openai==3.38.0`, `qdrant-client==1.17.1`; `.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt` (o `pip install` dei due pacchetti). `compose.yaml`: servizio `qdrant` con `image: qdrant/qdrant:v1.17.1`, `ports: ["127.0.0.1:6335:6333"]`, `volumes: [qdrant_data:/qdrant/storage]`, commento «Lezione 7: database vettoriale del RAG, API e dashboard su 127.0.0.1:6335»; `qdrant_data:` sotto `volumes`. Aggiornare il commento in testa al file (cinque servizi). `.env.example`: tutte le variabili della spec sez. 14 con commento, `EMBEDDING_MODEL=text-embedding-nomic-embed-text-v1.5`, prefissi tra virgolette doppie (`EMBEDDING_PREFIX_DOCUMENTO="search_document: "`) perché lo spazio finale conta, `RAG_TITOLO_NEL_TESTO=false`.
- [ ] **Step 6:** `docker compose config --quiet` → nessun errore; `python -m pytest tests/test_requirements.py tests/test_rag_config.py` → PASS.
- [ ] **Step 7: Commit** `feat(rag): configurazione, dipendenze e servizio Qdrant` (file: `rag/__init__.py`, `rag/config.py`, `tests/test_rag_config.py`, `requirements.txt`, `.env.example`, `compose.yaml`).

### Task 2: Corpus — lettura, capitoli, introduzioni, pulizia

**Files:**
- Create: `rag/corpus.py`, `tests/data/artusi_estratto.txt`, `tests/test_rag_corpus.py`

**Interfaces:**
- Produces (in `rag/corpus.py`):
  - `CHAPTERS: tuple[tuple[str, str], ...]` — 23 coppie (riga maiuscola, nome leggibile) nell'ordine della spec sez. 4.
  - `PARENT_INTROS: dict[str, str] = {"MINESTRE": "Minestre"}`.
  - `FONTE: str` (testo esatto della Global Constraints).
  - `class CorpusError(Exception)`.
  - `@dataclass(frozen=True) class Paragraph: testo: str; elenco: bool = False; dosi: bool = False` — `elenco` = righe tenute una per riga (testo con `\n`); `dosi` = elenco delle dosi (prima riga con rientro di 2 spazi).
  - `@dataclass(frozen=True) class Document: tipo: str; documento_id: str; numero: int | None; titolo: str; capitolo: str | None; paragrafi: tuple[Paragraph, ...]` — `tipo` `"ricetta"`/`"introduzione"`; `documento_id` `ricetta-089` (tre cifre) o `intro-<slug>`; titolo dell'introduzione `Introduzione: <nome>`; introduzione di `MINESTRE`: `documento_id="intro-minestre"`, `capitolo=None`.
  - `parse_corpus(text: str, chapters=CHAPTERS, parent_intros=PARENT_INTROS, expected_recipes: int = 790) -> list[Document]` — documenti in ordine di testo; `CorpusError` se mancano i marcatori (`*** START…`, `RICETTE`, `APPENDICE`), se le ricette non sono esattamente 1…expected, se un capitolo non compare una e una sola volta.
  - `load_corpus(path: Path) -> list[Document]` — legge UTF-8 con `encoding="utf-8-sig"`, normalizza `\r\n`/`\r` a `\n`; `CorpusError("Corpus non trovato: <path>. Copia il ricettario in data/artusi.txt (vedi README).")` se manca.
  - `chapter_slug(name: str) -> str` — `"Torte e dolci al cucchiaio"` → `"torte-e-dolci-al-cucchiaio"` (minuscolo, accenti tolti, sequenze di caratteri non alfanumerici → `-`).
  - `normalize_chapter(value: str, chapters=CHAPTERS) -> str` — nome canonico; confronto senza maiuscole, accenti e spazi esterni; `ValueError("Capitolo sconosciuto: '<value>'. Valori validi: <23 nomi separati da virgola>.")`.

- [ ] **Step 1: Creare l'estratto** `tests/data/artusi_estratto.txt` copiando righe vere da `data/artusi.txt` (o da `C:\Users\MarcoCecchetto\Downloads\Ricettario.txt`), a capo CRLF come l'originale: marcatore `*** START…`, qualche riga di frontespizio, la riga `RICETTE`, `BRODI, GELATINA E SUGHI`, ricette 1–6 (la 3 ha dosi con riga di continuazione a 4 spazi), `MINESTRE` con l'introduzione (si può accorciare a due paragrafi), `MINESTRE IN BRODO`, ricetta 7 intera (lunga, oltre 1200 caratteri), poi `APPENDICE`, due righe dell'indice finale (`  Brodo, 37`) e il marcatore `*** END…`. Adattamenti dichiarati in un commento del test, non nel file: inserire nella ricetta 2 una riga isolata `RICETTA A` (maiuscola interna), una riga `137. Mettete il composto al fuoco…` (numero fuori sequenza), un paragrafo di versi rientrati di 6 spazi, una riga `————` e un `_corsivo_`.
- [ ] **Step 2: Test che falliscono** in `tests/test_rag_corpus.py` (con `CH = (("BRODI, GELATINA E SUGHI", "Brodi, gelatina e sughi"), ("MINESTRE IN BRODO", "Minestre in brodo"))` e `expected_recipes=7`):
  - `test_documenti_estratto`: 8 documenti; tipi `["ricetta"]*6 + ["introduzione", "ricetta"]`; `docs[6].documento_id == "intro-minestre"`, `capitolo is None`, `titolo == "Introduzione: Minestre"`; `docs[7].numero == 7`, `capitolo == "Minestre in brodo"`, `documento_id == "ricetta-007"`.
  - `test_righe_interne_restano_testo`: «RICETTA A» e «137. Mettete il composto» compaiono nei paragrafi della ricetta 2; nessun documento in più.
  - `test_indice_e_appendice_esclusi`: nessun paragrafo contiene `Brodo, 37`.
  - `test_pulizia_paragrafi`: righe a ~70 caratteri unite (nessun `\n` nei paragrafi normali); `_corsivo_` → `corsivo`; riga `————` assente; «(vedi N. 323)» presente nella ricetta 3.
  - `test_elenco_dosi`: nella ricetta 3 un `Paragraph` con `elenco=True, dosi=True` che ha come riga intera `Una zampa di vitella di latte, oppure grammi 150 di zampa di vitella.`; i versi della ricetta 2: `elenco=True, dosi=False`, una riga per verso.
  - `test_corpus_ricetta_mancante`: togliendo la riga `4. Sugo di carne` dal testo → `CorpusError` che cita la ricetta 4.
  - `test_corpus_capitolo_doppio`: duplicando la riga `MINESTRE IN BRODO` → `CorpusError` che nomina il capitolo.
  - `test_corpus_senza_marcatori`: testo senza `RICETTE` → `CorpusError`.
  - `test_load_corpus_bom_e_crlf` (Review Focus): l'estratto scritto in `tmp_path` con BOM e con a capo `\r` misti → stessi documenti di `parse_corpus`.
  - `test_load_corpus_mancante`: percorso inesistente → `CorpusError` con «data/artusi.txt».
  - `test_chapter_slug`: `"Erbaggi e legumi"` → `"erbaggi-e-legumi"`; `"Brodi, gelatina e sughi"` → `"brodi-gelatina-e-sughi"`.
  - `test_normalize_chapter_varianti` (Review Focus): `"piatti di PESCE"` → `"Piatti di pesce"`; `" Erbaggi e legumi "` → `"Erbaggi e legumi"`; `"Fritti"` → `"Fritti"`; `"Dolci"` → `ValueError` il cui messaggio contiene `"Cose diverse"`.
  - `test_capitoli_23`: `len(CHAPTERS) == 23` e i nomi leggibili coincidono con la spec sez. 4.
- [ ] **Step 3:** `python -m pytest tests/test_rag_corpus.py -v` → FAIL.
- [ ] **Step 4: Implementare `rag/corpus.py`** seguendo esattamente le regole della spec sez. 4 (delimitazione, riconoscimento di capitoli, ricette in sequenza, introduzioni, pulizia). Per le introduzioni: testo fra intestazione (capitolo o `MINESTRE`) e la prima ricetta, solo se non vuoto dopo la pulizia; `capitolo` = nome del capitolo, `None` per `MINESTRE`.
- [ ] **Step 5:** stesso comando → PASS.
- [ ] **Step 6: Verifica sul corpus vero** (se `data/artusi.txt` esiste; altrimenti copiarlo: `Copy-Item "$env:USERPROFILE\Downloads\Ricettario.txt" data\artusi.txt`): `python -c "from pathlib import Path; from rag.corpus import load_corpus; d=load_corpus(Path('data/artusi.txt')); print(sum(x.tipo=='ricetta' for x in d), sum(x.tipo=='introduzione' for x in d))"` → `790 13`.
- [ ] **Step 7: Commit** `feat(rag): lettura e pulizia del ricettario` (file: `rag/corpus.py`, `tests/data/artusi_estratto.txt`, `tests/test_rag_corpus.py`).

### Task 3: Chunking

**Files:**
- Create: `rag/chunking.py`, `tests/test_rag_chunking.py`

**Interfaces:**
- Consumes: `Document`, `Paragraph` (Task 2).
- Produces:
  - `@dataclass(frozen=True) class Chunk: documento: Document; posizione: int; n_chunk: int; testo: str` con proprietà `id_passaggio: str` → ricetta `f"{numero}.{posizione}"` (`"89.1"`), introduzione `f"{documento_id}.{posizione}"` (`"intro-piatti-di-pesce.0"`).
  - `chunk_document(doc: Document, size: int, overlap: int) -> list[Chunk]`.
  - `chunk_corpus(docs: list[Document], size: int, overlap: int) -> list[Chunk]`.

- [ ] **Step 1: Test che falliscono** in `tests/test_rag_chunking.py`, con documenti costruiti a mano (helper `doc(*paragrafi)`) e due casi sull'estratto del Task 2:
  - `test_documento_corto_un_chunk`: due paragrafi da 100 caratteri, size 1200 → 1 chunk, testo = paragrafi separati da `"\n\n"`, `n_chunk == 1`.
  - `test_limite_rispettato`: sull'estratto (ricetta 7) e su paragrafi casuali deterministici, ogni `len(chunk.testo) <= size` con `size=300, overlap=60`.
  - `test_paragrafi_interi`: paragrafi da 500, 500, 500 con size 1200, overlap 0 → chunk 0 = primi due paragrafi interi, chunk 1 = il terzo.
  - `test_riempimento_a_frasi`: chunk corrente di 300 caratteri (< size/2) e paragrafo successivo di 1100 → il paragrafo si divide a fine frase e il primo chunk si riempie; nessuna frase spezzata (ogni chunk termina con `.`, `!`, `?`, `»` o `;`).
  - `test_elenco_diviso_alle_righe`: elenco di 40 righe da 40 caratteri con size 400 → ogni chunk è composto da righe intere dell'elenco.
  - `test_frase_lunghissima`: una sola frase senza punteggiatura di 3000 caratteri, size 1200 → chunk ≤ 1200 divisi fra parole (nessuna parola tagliata).
  - `test_overlap_frasi_intere`: il chunk 1 inizia con le ultime frasi intere del chunk 0, lunghe in totale ≤ overlap.
  - `test_overlap_vuoto`: ultima frase del chunk 0 più lunga di overlap → il chunk 1 non ripete nulla.
  - `test_nessun_chunk_solo_overlap`: in nessun caso dei test precedenti un chunk coincide con l'overlap del precedente.
  - `test_deterministico`: due chiamate → liste uguali.
  - `test_id_passaggio`: ricetta 89 posizione 1 → `"89.1"`; introduzione `intro-piatti-di-pesce` posizione 0 → `"intro-piatti-di-pesce.0"`.
  - `test_chunk_corpus_posizioni`: posizioni 0…n-1 e `n_chunk` uguale per tutti i chunk di un documento.
- [ ] **Step 2:** `python -m pytest tests/test_rag_chunking.py -v` → FAIL.
- [ ] **Step 3: Implementare `rag/chunking.py`** con l'algoritmo della spec sez. 5 (passi 1–6). Frasi divise con `re.split(r"(?<=[.!?»;])\s+", testo)`; un elenco usa le sue righe come unità al posto delle frasi; overlap costruito dalle stesse unità (frasi o righe).
- [ ] **Step 4:** stesso comando → PASS.
- [ ] **Step 5: Verifica sul corpus vero:** `python -c "from pathlib import Path; from rag.corpus import load_corpus; from rag.chunking import chunk_corpus; c=chunk_corpus(load_corpus(Path('data/artusi.txt')),1200,200); print(len(c), max(len(x.testo) for x in c))"` → circa 1100 chunk (la simulazione dava 1096; scarti piccoli dovuti alla pulizia sono attesi), massimo ≤ 1200. Riportare il numero esatto nel resoconto del task.
- [ ] **Step 6: Commit** `feat(rag): chunking per ricetta con overlap a frasi intere`.

### Task 4: Embedder LM Studio e embedder finto

**Files:**
- Create: `rag/embedder.py`, `tests/rag_fakes.py`, `tests/test_rag_embedder.py`

**Interfaces:**
- Consumes: `Chunk` (Task 3); `assistant.llm.list_models`, `assistant.llm.LMStudioUnavailable`.
- Produces:
  - `class EmbeddingError(Exception)`.
  - `class LMStudioEmbedder: __init__(self, base_url: str, model: str, timeout: float, batch_size: int, client=None)`; attributo `model`; `embed(texts: list[str]) -> list[list[float]]` — chiamate `client.embeddings.create(model=..., input=lotto)` a lotti di `batch_size`, ordine preservato; `client` predefinito `openai.OpenAI(base_url=base_url, api_key="lm-studio", timeout=timeout)`. Errori `openai.APIError`/`openai.APIConnectionError` → `EmbeddingError("LM Studio non raggiungibile o errore negli embedding su <base_url>: …")`; numero di vettori diverso dai testi o lunghezze diverse → `EmbeddingError`.
  - `check_embedding_model(base_url: str, model: str, timeout: float, list_models=list_models) -> None` — `EmbeddingError` se LM Studio non risponde o se `model` non è fra i modelli (messaggio con l'elenco dei disponibili).
  - `document_text(chunk: Chunk, prefix: str) -> str` → `prefix + chunk.testo` (la modifica B la estende).
  - `query_text(question: str, prefix: str) -> str` → `prefix + question.strip()`.
  - In `tests/rag_fakes.py`: `class FakeEmbedder` con `model = "finto-embed"`, `dim = 64`, `calls: list[list[str]]` (testi di ogni chiamata), `fail_on_call: int | None = None` (solleva `EmbeddingError` a quella chiamata, contando da 1); vettori deterministici: per ogni parola minuscola (`re.findall(r"\w+", text.lower())`) si incrementa la componente `int(hashlib.md5(parola.encode()).hexdigest(), 16) % dim` (mai `hash()`: cambia a ogni esecuzione); vettore nullo → componente 0 a 1.

- [ ] **Step 1: Test che falliscono** in `tests/test_rag_embedder.py` (client OpenAI finto con `embeddings.create` che registra gli input e restituisce oggetti con `.data[i].embedding`):
  - `test_embed_a_lotti`: 70 testi, batch 32 → 3 chiamate da 32, 32, 6; 70 vettori nell'ordine dei testi.
  - `test_embed_vettori_mancanti` (Review Focus): il client restituisce 31 vettori per 32 testi → `EmbeddingError`; dimensioni diverse fra i vettori → `EmbeddingError`.
  - `test_embed_lmstudio_spento`: il client solleva `openai.APIConnectionError` → `EmbeddingError` con l'indirizzo.
  - `test_check_embedding_model`: `list_models` finto senza il modello → `EmbeddingError` con l'elenco; `LMStudioUnavailable` → `EmbeddingError`; modello presente → nessun errore.
  - `test_testi_con_prefisso`: `document_text` e `query_text` con prefissi della spec e con prefisso vuoto.
  - `test_fake_embedder_deterministico`: stesso testo → stesso vettore; testi diversi → vettori diversi; `calls` registra i testi.
- [ ] **Step 2:** `python -m pytest tests/test_rag_embedder.py -v` → FAIL.
- [ ] **Step 3: Implementare** `rag/embedder.py` e `tests/rag_fakes.py`.
- [ ] **Step 4:** stesso comando → PASS.
- [ ] **Step 5: Commit** `feat(rag): embedding con LM Studio a lotti`.

### Task 5: Indice Qdrant

**Files:**
- Create: `rag/index.py`, `tests/test_rag_index.py`

**Interfaces:**
- Produces:
  - `NAMESPACE: uuid.UUID` (costante fissa scelta una volta) e `point_id(id_passaggio: str) -> str` → `str(uuid.uuid5(NAMESPACE, id_passaggio))`.
  - `class QdrantUnavailable(Exception)`, `class CollectionMissing(Exception)`.
  - `@dataclass(frozen=True) class CollectionMeta: modello_embedding: str; dimensione: int; prefisso_documento: str; prefisso_domanda: str` con `as_dict()`.
  - `class ChunkIndex: __init__(self, client: QdrantClient, collection: str)` con:
    - `meta() -> dict | None` — metadati della collezione (`get_collection(...).config.metadata`), `None` se la collezione non esiste;
    - `create(meta: CollectionMeta) -> None` — coseno, `size=meta.dimensione`, `metadata=meta.as_dict()`, indici keyword su `capitolo` e `tipo`;
    - `drop() -> None`;
    - `payloads() -> dict[str, dict]` — id del punto → payload, con scroll paginato senza vettori;
    - `upsert(points: list[tuple[str, list[float], dict]]) -> None`;
    - `set_payloads(items: list[tuple[str, dict]]) -> None` — sostituisce il payload senza toccare il vettore (`overwrite_payload`);
    - `delete(ids: list[str]) -> None`; `count() -> int` (esatto);
    - `search(vector: list[float], k: int, capitolo: str | None = None) -> list[tuple[float, dict]]` — `query_points` con `query_filter` `must` su `capitolo` se indicato; `CollectionMissing` se la collezione non esiste.
  - Errori di connessione di qdrant-client (`qdrant_client.http.exceptions.ResponseHandlingException`, `httpx.HTTPError`, `ConnectionError`) → `QdrantUnavailable("Qdrant non raggiungibile su <url>: controlla docker compose ps e QDRANT_URL.")`; l'url arriva da un parametro `url: str = ""` del costruttore, usato solo nel messaggio.

- [ ] **Step 1: Test che falliscono** in `tests/test_rag_index.py` con `QdrantClient(":memory:")`:
  - `test_point_id_stabile`: stesso id_passaggio → stesso UUID; diversi → diversi.
  - `test_create_e_meta`: prima `meta() is None`; dopo `create` i metadati coincidono con `as_dict()`.
  - `test_upsert_count_payloads`: 3 punti → `count() == 3`; `payloads()` restituisce i payload; un secondo upsert con gli stessi id → ancora 3.
  - `test_set_payloads_tiene_il_vettore`: dopo `set_payloads` il payload è nuovo e `search` con il vettore originale restituisce il punto con score ≈ 1.
  - `test_delete`: rimossi gli id indicati.
  - `test_search_filtro_capitolo`: punti in due capitoli, `search(v, 5, capitolo="Fritti")` → solo `Fritti`, al più 5.
  - `test_search_collezione_assente`: → `CollectionMissing`.
  - `test_qdrant_irraggiungibile`: `QdrantClient(url="http://127.0.0.1:1", timeout=1)` → `meta()` solleva `QdrantUnavailable` con «docker compose ps».
- [ ] **Step 2:** `python -m pytest tests/test_rag_index.py -v` → FAIL.
- [ ] **Step 3: Implementare** `rag/index.py`.
- [ ] **Step 4:** stesso comando → PASS.
- [ ] **Step 5: Commit** `feat(rag): collezione Qdrant con ID stabili e metadati`.

### Task 6: Ingestion

**Files:**
- Create: `rag/ingest.py`, `tests/test_rag_ingest.py`

**Interfaces:**
- Consumes: `RagSettings`, `load_rag_settings` (Task 1); `load_corpus`, `FONTE`, `CorpusError` (Task 2); `chunk_corpus`, `Chunk` (Task 3); `LMStudioEmbedder`, `check_embedding_model`, `document_text`, `EmbeddingError` (Task 4); `ChunkIndex`, `CollectionMeta`, `point_id`, `QdrantUnavailable` (Task 5).
- Produces:
  - `class CollectionMismatch(Exception)` (la usa anche la ricerca).
  - `check_meta(found: dict, expected_model: str, prefix_doc: str, prefix_query: str, collection: str) -> None` — `CollectionMismatch` con il messaggio della spec sez. 8 se modello o prefissi differiscono.
  - `impronta(model: str, text: str) -> str` → SHA-256 esadecimale di `f"{model}\n{text}"`.
  - `build_payload(chunk: Chunk, impronta: str) -> dict` — campi della spec sez. 6 (senza `contiene_dosi`, aggiunto dalla modifica A).
  - `indexed_text(chunk: Chunk, settings: RagSettings) -> str` → per ora `document_text(chunk, settings.prefix_documento)`.
  - `@dataclass class IngestReport: chunk: int; calcolati: int; riusati: int; prima: int; dopo: int; aggiunti: int; aggiornati: int; rimossi: int`.
  - `run_ingest(chunks: list[Chunk], embedder, index: ChunkIndex, settings: RagSettings, recreate: bool = False) -> IngestReport`.
  - `main(argv: list[str] | None = None) -> int` — opzione `--ricrea`.

Algoritmo di `run_ingest` (non lo determinano firme e test):
1. `found = index.meta()`; se `recreate` e la collezione esiste → `drop()`, `found = None`; se `found` → `check_meta` (prima di qualsiasi embedding).
2. `esistenti = index.payloads()` se `found` altrimenti `{}`; `prima = len(esistenti)`.
3. Per ogni chunk: `pid = point_id(chunk.id_passaggio)`, `text = indexed_text(...)`, `imp = impronta(embedder.model, text)`, `payload = build_payload(chunk, imp)`. Se `esistenti[pid]["impronta"] == imp`: se il payload è diverso va in `da_aggiornare`, altrimenti nulla (riusato in entrambi i casi); se no va in `da_calcolare`.
4. `da_calcolare` a lotti di `settings.embedding_batch`: `embed`, poi `upsert` subito (un'interruzione lascia salvati i lotti finiti); al primo lotto, se la collezione non esiste, `create(CollectionMeta(embedder.model, len(vettore), prefissi))`; se esiste e `len(vettore) != found["dimensione"]` → `CollectionMismatch`.
5. `set_payloads(da_aggiornare)`; `delete` degli id in `esistenti` non prodotti dal chunking; `dopo = index.count()`.

- [ ] **Step 1: Test che falliscono** in `tests/test_rag_ingest.py` (estratto del Task 2 con `CH` ed `expected_recipes=7`, `chunk_corpus(..., 300, 60)` per avere più chunk, `FakeEmbedder`, `QdrantClient(":memory:")`, `RagSettings` costruite a mano con `embedding_batch=4`):
  - `test_prima_ingestion`: `calcolati == chunk == dopo`, `prima == 0`, `rimossi == 0`; metadati della collezione con `modello_embedding="finto-embed"`, `dimensione=64`.
  - `test_seconda_ingestion_identica`: seconda esecuzione → `calcolati == 0`, `riusati == chunk`, `prima == dopo`, nessuna nuova chiamata al FakeEmbedder.
  - `test_payload`: per il chunk 0 della ricetta 7: `tipo="ricetta"`, `documento_id="ricetta-007"`, `numero=7`, `titolo="Cappelletti all'uso di Romagna"`, `capitolo="Minestre in brodo"`, `posizione=0`, `id_passaggio="7.0"`, `fonte == FONTE`, `testo == chunk.testo`, `impronta` di 64 caratteri esadecimali; per l'introduzione `numero is None`, `capitolo is None`.
  - `test_punti_in_eccesso_rimossi`: ingestion con size 300, poi con size 1200 → `rimossi > 0`, `dopo == len(chunk_corpus(..., 1200, 60))`.
  - `test_modello_diverso_bloccato`: collezione creata con un FakeEmbedder `model="altro"` → `CollectionMismatch` il cui messaggio contiene «--ricrea», nessuna chiamata di embedding; con `recreate=True` → passa e i metadati hanno il nuovo modello.
  - `test_prefisso_diverso_bloccato`: stessa cosa cambiando `prefix_documento`.
  - `test_ingest_dopo_interruzione` (Review Focus): `FakeEmbedder(fail_on_call=2)` → `EmbeddingError` e nella collezione restano i punti del primo lotto; nuova esecuzione con un embedder sano → `calcolati == chunk - 4`, `dopo == chunk`, nessun duplicato.
  - `test_testo_inviato_con_prefisso`: i testi in `FakeEmbedder.calls` iniziano con `settings.prefix_documento`.
  - `test_main_corpus_mancante` e `test_main_qdrant_irraggiungibile`: `main` con ambiente finto (patch di `os.environ` e di `load_dotenv`, come in `tests/test_main.py`) → ritorna 1 e il messaggio va su stderr senza traceback.
- [ ] **Step 2:** `python -m pytest tests/test_rag_ingest.py -v` → FAIL.
- [ ] **Step 3: Implementare `rag/ingest.py`.** `main`: UTF-8 su stdout/stderr, `load_dotenv()`, `load_rag_settings(os.environ)`, `load_corpus(Path(settings.corpus_file))` (relativo alla radice del progetto come `SCOPE_FILE`), riga `Corpus: 790 ricette, 13 introduzioni, 23 capitoli`, `chunk_corpus`, riga `Chunk: N (dimensione 1200, overlap 200)`, `check_embedding_model`, `ChunkIndex(QdrantClient(url=settings.qdrant_url), settings.collection, url=settings.qdrant_url)`, `run_ingest`, righe `Embedding calcolati: X, riusati: Y` e `Punti: prima P0, dopo P1 (aggiunti A, aggiornati U, rimossi R)`. `ConfigError`, `CorpusError`, `EmbeddingError`, `QdrantUnavailable`, `CollectionMismatch` → messaggio su stderr, return 1. `if __name__ == "__main__": sys.exit(main())`.
- [ ] **Step 4:** stesso comando → PASS.
- [ ] **Step 5: Commit** `feat(rag): ingestion ripetibile con impronte e upsert`.

### Task 7: Ricerca

**Files:**
- Create: `rag/ricerca.py`, `tests/test_rag_ricerca.py`

**Interfaces:**
- Consumes: `normalize_chapter` (Task 2); `query_text`, `LMStudioEmbedder`, `EmbeddingError` (Task 4); `ChunkIndex`, `CollectionMissing`, `QdrantUnavailable` (Task 5); `check_meta`, `CollectionMismatch` (Task 6).
- Produces:
  - `MAX_TOP_K = 10`, `DEFAULT_TOP_K = 5`, `class SearchError(Exception)`.
  - `@dataclass(frozen=True) class Risultato: rango: int; score: float; id_passaggio: str; documento_id: str; tipo: str; numero: int | None; titolo: str; capitolo: str | None; posizione: int; n_chunk: int; testo: str; fonte: str`.
  - `@dataclass(frozen=True) class EsitoRicerca: risultati: list[Risultato]; k: int; nota: str = ""`.
  - `class Ricercatore: __init__(self, embedder, index: ChunkIndex, prefisso_documento: str, prefisso_domanda: str)`; `cerca(domanda: str, k: int = DEFAULT_TOP_K, capitolo: str | None = None) -> EsitoRicerca`.
  - `format_esito(esito: EsitoRicerca) -> str`; `main(argv: list[str] | None = None) -> int`.

Regole di `cerca`: domanda vuota dopo `strip` → `SearchError("La domanda è vuota.")`; `k < 1` → `SearchError("k deve essere almeno 1.")`; `k > MAX_TOP_K` → k = 10 e `nota = "k ridotto da <k> a 10 (massimo consentito)."`; `capitolo` passato da `normalize_chapter` (`ValueError` → `SearchError` con lo stesso messaggio); `index.meta()` `None` → `CollectionMissing("La collezione <nome> non esiste: esegui python -m rag.ingest.")`; poi `check_meta` (modello e prefissi; il modello è `embedder.model`); vettore = `embedder.embed([query_text(domanda, prefisso_domanda)])[0]`.

- [ ] **Step 1: Test che falliscono** in `tests/test_rag_ricerca.py` (collezione popolata con `run_ingest` sull'estratto):
  - `test_cerca_ordine_e_campi`: domanda con parole della ricetta 3 → primo risultato `numero == 3`, ranghi 1…k, score decrescenti, `testo` = testo originale del chunk (senza prefisso).
  - `test_cerca_domanda_vuota`: `"   "` → `SearchError`.
  - `test_cerca_k`: `k=0` → `SearchError`; `k=25` → `esito.k == 10` e nota «k ridotto da 25 a 10».
  - `test_cerca_capitolo`: `capitolo="minestre IN brodo"` → tutti i risultati con `capitolo == "Minestre in brodo"`; `capitolo="Dolci"` → `SearchError` con l'elenco.
  - `test_cerca_collezione_assente` (Review Focus): indice vuoto → `CollectionMissing` con «python -m rag.ingest».
  - `test_cerca_modello_diverso`: Ricercatore con FakeEmbedder `model="altro"` → `CollectionMismatch`.
  - `test_format_esito`: contiene rango, score con 3 decimali, `id_passaggio`, `7. Cappelletti all'uso di Romagna` (o `Introduzione: Minestre`), capitolo, `1/n` e il testo; con nota, la nota in testa.
  - `test_main_errori`: domanda vuota → return 1 con il messaggio su stderr.
- [ ] **Step 2:** `python -m pytest tests/test_rag_ricerca.py -v` → FAIL.
- [ ] **Step 3: Implementare `rag/ricerca.py`.** Riga di comando con argparse: `domanda` (posizionale), `--capitolo`, `--k` (int, predefinito 5); `main` costruisce embedder e indice dalla configurazione come in `ingest.main` e gestisce gli stessi errori più `SearchError`, `CollectionMissing`.
- [ ] **Step 4:** stesso comando → PASS.
- [ ] **Step 5: Commit** `feat(rag): ricerca top-k con filtro per capitolo`.

### Task 8: Valutazione

**Files:**
- Create: `rag/valuta.py`, `config/domande_rag.json`, `tests/test_rag_valuta.py`

**Interfaces:**
- Consumes: `Ricercatore`, `EsitoRicerca` (Task 7).
- Produces:
  - `@dataclass(frozen=True) class Domanda: domanda: str; attese: list[str]; capitolo: str | None = None; solo_dosi: bool = False`; `load_domande(path: Path) -> list[Domanda]`.
  - `@dataclass(frozen=True) class RigaValutazione: numero: int; domanda: str; attese: list[str]; posizione: int | None; score_fonte: float | None; score_migliore: float | None; primo: str | None`.
  - `valuta(domande: list[Domanda], ricercatore: Ricercatore, k: int = 5, filtri: bool = False) -> list[RigaValutazione]` — `posizione` = rango del primo risultato il cui `documento_id` è in `attese` (`None` = assente o domanda senza risposta); con `filtri` passa `capitolo` (e, dopo la modifica A, `solo_dosi`).
  - `riepilogo(righe: list[RigaValutazione]) -> dict` con chiavi `trovate`, `con_risposta`, `mrr` (media di 1/posizione sulle domande con risposta, 0 se assente), `media_con`, `media_senza` (media dello score migliore).
  - `tabella_markdown(righe: list[RigaValutazione], intestazione: dict[str, str]) -> str`.
  - `main(argv: list[str] | None = None) -> int` — `--k`, `--filtri`, `--out FILE` (scritto in UTF-8; senza `--out` su stdout).

- [ ] **Step 1: `config/domande_rag.json`** con le 11 domande della spec sez. 11 (testo, `attese` con i `documento_id` esatti, `ricetta-078`… a tre cifre; 10 e 11 con `attese: []`). Filtri: per ora nessuno.
- [ ] **Step 2: Test che falliscono** in `tests/test_rag_valuta.py` (ricercatore finto che restituisce `EsitoRicerca` preparati):
  - `test_posizione_trovata`: fonte attesa al rango 3 → `posizione == 3`, `score_fonte` di quel risultato, `primo` = `id_passaggio` del rango 1.
  - `test_fonte_assente`: → `posizione is None`.
  - `test_piu_attese`: attese `["ricetta-455", "ricetta-456"]`, la 456 al rango 2 → 2.
  - `test_riepilogo`: posizioni 1, 4, assente + una senza risposta → `trovate == 2`, `con_risposta == 3`, `mrr == (1 + 0.25 + 0) / 3`, medie corrette.
  - `test_tabella`: intestazione con le chiavi passate, una riga per domanda, «assente» e «—» dove servono, riepilogo in fondo.
  - `test_domande_rag_json`: il file vero si carica, 11 domande, tutti gli `attese` hanno forma `ricetta-\d{3}` o `intro-…`.
  - `test_filtri_passati`: con `filtri=True` il ricercatore finto riceve `capitolo` della domanda; senza, `None`.
- [ ] **Step 3:** `python -m pytest tests/test_rag_valuta.py -v` → FAIL.
- [ ] **Step 4: Implementare `rag/valuta.py`**. Intestazione di `main`: modello, collezione, punti (`index.count()`), dimensione e overlap, titolo nel testo sì/no, k, filtri sì/no, data.
- [ ] **Step 5:** `python -m pytest tests/test_rag_valuta.py -v` → PASS.
- [ ] **Step 6: Commit** `feat(rag): valutazione su domande con fonte attesa`.

### Task 9: Prova reale di partenza e documentazione (controller, non subagent)

Prerequisiti: LM Studio acceso con `text-embedding-nomic-embed-text-v1.5` disponibile (si carica alla prima richiesta), Docker Desktop acceso, `.env` con le variabili RAG (copiarle da `.env.example` dopo averle mostrate all'utente).

- [ ] **Step 1:** `Copy-Item "$env:USERPROFILE\Downloads\Ricettario.txt" data\artusi.txt` (se non già fatto); `docker compose up -d qdrant`; `docker compose ps` mostra `qdrant` attivo.
- [ ] **Step 2:** `python -m rag.ingest` → righe `Corpus: 790 ricette, 13 introduzioni, 23 capitoli`, `Chunk: N`, `Punti: prima 0, dopo N`. Annotare il tempo.
- [ ] **Step 3:** `python -m rag.ingest` di nuovo → `Embedding calcolati: 0, riusati: N`, `Punti: prima N, dopo N`.
- [ ] **Step 4:** dashboard `http://127.0.0.1:6335/dashboard`: collezione `ricette` con N punti e metadati del modello (o `Invoke-RestMethod http://127.0.0.1:6335/collections/ricette`).
- [ ] **Step 5:** `python -m rag.valuta --out docs/valutazioni/partenza.md` → tabella di partenza. Due query commentate: `python -m rag.ricerca "Come si frigge il pollo?" --capitolo Fritti --k 3` e `python -m rag.ricerca "Che vino si usa per il pollo alla cacciatora?"`.
- [ ] **Step 6: Documentazione:** `docs/retrieval.md` (scelte in breve, conteggi delle due ingestion, tabella di partenza con il comando, le due query commentate); README sezione «RAG: ingestion e ricerca (lezione 7)» con i comandi appena verificati (copia del corpus, Qdrant, ingestion, ricerca, valutazione, `--ricrea`) e diagnosi degli errori tipici della slide 23; CLAUDE.md (struttura `rag/`, comandi, regole stabili della slide 24, RAG non più da non anticipare, `qdrant` quinto servizio, Confini e Obiettivo aggiornati). Mostrare all'utente l'esito prima di proseguire.
- [ ] **Step 7: Commit** `docs: valutazione di partenza del RAG e istruzioni` (file: `docs/retrieval.md`, `docs/valutazioni/partenza.md`, `README.md`, `CLAUDE.md`).

### Task 10: Modifica A — `contiene_dosi`

**Files:**
- Modify: `rag/chunking.py`, `rag/ingest.py` (`build_payload`), `rag/index.py` (indice bool e filtro), `rag/ricerca.py` (`solo_dosi`, `--solo-dosi`), `rag/valuta.py` (filtro `solo_dosi` con `--filtri`), `config/domande_rag.json` (domande 1 e 7 con `"solo_dosi": true`)
- Test: `tests/test_rag_chunking.py`, `tests/test_rag_ingest.py`, `tests/test_rag_index.py`, `tests/test_rag_ricerca.py`, `tests/test_rag_valuta.py`

**Interfaces:**
- Produces: `Chunk.contiene_dosi: bool = False` (vero se il chunk contiene almeno una riga di un `Paragraph` con `dosi=True`, anche come overlap); payload `contiene_dosi`; `ChunkIndex.create` crea anche l'indice bool `contiene_dosi`, e `ChunkIndex.ensure_indexes() -> None` lo crea su una collezione esistente (idempotente, chiamato da `run_ingest`); `ChunkIndex.search(vector, k, capitolo=None, solo_dosi=False)`; `Ricercatore.cerca(domanda, k=5, capitolo=None, solo_dosi=False)`.

- [ ] **Step 1: Test che falliscono:**
  - `test_contiene_dosi` (chunking): chunk della ricetta 3 con l'elenco → `True`; chunk dei versi della ricetta 2 → `False`; ricetta senza elenco → `False`.
  - `test_ingest_aggiunge_campo_senza_embedding` (ingest): collezione creata con una `build_payload` senza il campo (simulare scrivendo i payload senza `contiene_dosi` con `set_payloads`), poi `run_ingest` → `calcolati == 0`, `aggiornati > 0`, ogni payload ha `contiene_dosi`, nessuna nuova chiamata al FakeEmbedder.
  - `test_search_solo_dosi` (index) e `test_cerca_solo_dosi_e_capitolo` (ricerca): tutti i risultati con `contiene_dosi == True`, combinato con il capitolo, al più k.
  - `test_filtri_solo_dosi` (valuta): con `filtri=True` la domanda con `solo_dosi` passa `solo_dosi=True`.
- [ ] **Step 2:** `python -m pytest tests/test_rag_*.py -v` → i nuovi FAIL.
- [ ] **Step 3: Implementare** le modifiche elencate.
- [ ] **Step 4:** `python -m pytest tests/test_rag_*.py -v` → PASS.
- [ ] **Step 5: Commit** `feat(rag): campo contiene_dosi e filtro sulle dosi`.

### Task 11: Prova reale della modifica A (controller)

- [ ] **Step 1:** `python -m rag.ingest` → `Embedding calcolati: 0`, `aggiornati N`, punti invariati.
- [ ] **Step 2:** `python -m rag.ricerca "Quanta farina serve per 400 grammi di patate negli gnocchi?" --solo-dosi --k 5` → tutti i risultati con dosi.
- [ ] **Step 3:** `python -m rag.valuta --filtri --out docs/valutazioni/dopo-a.md`; confronto con la partenza in `docs/retrieval.md` (sezione modifica A: conteggi, tabella, casi migliorati o peggiorati).
- [ ] **Step 4: Commit** `docs: valutazione dopo la modifica A`.

### Task 12: Modifica B — titolo nel testo indicizzato

**Files:**
- Modify: `rag/embedder.py` (`document_text`), `rag/ingest.py` (`indexed_text`), `rag/config.py` (predefinito `titolo_nel_testo=True`), `.env.example` (`RAG_TITOLO_NEL_TESTO=true`)
- Test: `tests/test_rag_embedder.py`, `tests/test_rag_ingest.py`, `tests/test_rag_config.py`

**Interfaces:**
- Produces: `document_text(chunk: Chunk, prefix: str, titolo_nel_testo: bool = False) -> str` → con `True`: `prefix + f"{titolo} — {capitolo}\n\n{testo}"`, senza ` — {capitolo}` se il capitolo è `None`; `indexed_text` passa `settings.titolo_nel_testo`.

- [ ] **Step 1: Test che falliscono:**
  - `test_document_text_con_titolo`: ricetta 7 → `"search_document: Cappelletti all'uso di Romagna — Minestre in brodo\n\n<testo>"`; introduzione «Minestre» → `"search_document: Introduzione: Minestre\n\n<testo>"`.
  - `test_ingest_titolo_ricalcola_senza_nuovi_punti`: ingestion con `titolo_nel_testo=False`, poi con `True` → `calcolati == chunk`, `prima == dopo`, collezione non ricreata (stessi metadati, nessun `drop`); i testi in `FakeEmbedder.calls` contengono il titolo; i payload `testo` restano senza titolo.
  - `test_rag_defaults` aggiornato: `titolo_nel_testo is True`.
- [ ] **Step 2:** `python -m pytest tests/test_rag_*.py -v` → i nuovi FAIL.
- [ ] **Step 3: Implementare.**
- [ ] **Step 4:** `python -m pytest tests/test_rag_*.py -v` → PASS.
- [ ] **Step 5: Commit** `feat(rag): titolo e capitolo nel testo indicizzato`.

### Task 13: Prova reale della modifica B, documentazione finale e merge (controller)

- [ ] **Step 1:** nel `.env` `RAG_TITOLO_NEL_TESTO=true`; `python -m rag.ingest` → `Embedding calcolati: N`, `Punti: prima N, dopo N`.
- [ ] **Step 2:** `python -m rag.valuta --filtri --out docs/valutazioni/dopo-b.md` (stesse condizioni della tabella dopo A); controllare la ricetta 208.
- [ ] **Step 3:** `docs/retrieval.md` completo: sezione B (conteggi, tabella, confronto con A, casi migliorati e peggiorati), conclusioni; README e CLAUDE.md allineati (`RAG_TITOLO_NEL_TESTO`, come riprodurre le tabelle precedenti).
- [ ] **Step 4:** suite completa `python -m pytest` con i servizi locali spenti → exit code 0; annotare passed/skipped.
- [ ] **Step 5: Commit** `docs: valutazione dopo la modifica B e resoconto del retrieval`.
- [ ] **Step 6:** review finale del branch; poi `git checkout developer`, `git merge --no-ff feature/rag-ingestion`, `git push origin developer`, `git branch -d feature/rag-ingestion`; aggiornare la memoria.
