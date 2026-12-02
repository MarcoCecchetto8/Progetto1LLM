"""Client MCP: avvia il server in stdio, legge il catalogo e offre tool LangChain sincroni."""

import asyncio
import os
import sys
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from concurrent.futures import Future
from pathlib import Path

from langchain_core.tools import BaseTool, StructuredTool, ToolException
from langchain_mcp_adapters.tools import load_mcp_tools
from mcp import ClientSession, StdioServerParameters
from mcp.shared.exceptions import McpError
from mcp.types import CONNECTION_CLOSED
from mcp.client.stdio import stdio_client
from pydantic import AnyUrl

from assistant.config import Settings


TOOLS_SERVER = "server degli strumenti"
SEARCH_SERVER = "server della ricerca"


class MCPConnectionError(Exception):
    """Server MCP non avviabile, terminato o senza risposta (non un errore dello strumento)."""

    def __init__(self, message: str, server: str = TOOLS_SERVER):
        super().__init__(message)
        self.server = server


class MCPResourceError(Exception):
    """Lettura di una resource rifiutata dal server (la sessione resta utilizzabile)."""


class MCPPromptError(Exception):
    """Prompt sconosciuto o rifiutato dal server (la sessione resta utilizzabile)."""


@dataclass(frozen=True)
class PromptArgument:
    name: str
    description: str
    required: bool


@dataclass(frozen=True)
class PromptInfo:
    name: str
    description: str
    arguments: tuple[PromptArgument, ...]


# Connessione chiusa dall'SDK (-32000) e timeout della richiesta (408, httpx.codes.REQUEST_TIMEOUT)
CONNECTION_CODES = (CONNECTION_CLOSED, 408)
PROJECT_ROOT = Path(__file__).resolve().parent.parent


def server_command() -> list[str]:
    return [sys.executable, "-m", "lab_server"]


def rag_server_command() -> list[str]:
    return [sys.executable, "-m", "rag_server"]


def server_env(settings: Settings) -> dict[str, str]:
    env = dict(os.environ)
    env["DEFAULT_TIMEZONE"] = settings.default_timezone
    env["LOG_LEVEL"] = settings.log_level
    preferences = Path(settings.preferences_file)
    env["PREFERENCES_FILE"] = str(preferences if preferences.is_absolute() else PROJECT_ROOT / preferences)
    # Senza DEBUG FastMCP non deve scrivere nel terminale: registra gli errori degli strumenti a livello ERROR
    env["FASTMCP_LOG_LEVEL"] = "DEBUG" if settings.log_level == "DEBUG" else "CRITICAL"
    return env


class MCPClient:
    """Una sola sessione MCP per tutta la durata del programma.

    Le librerie MCP sono asincrone: la sessione vive in un ciclo asyncio su un thread dedicato,
    e i tool restituiti lo usano in modo sincrono, così grafo e terminale restano sincroni.
    """

    def __init__(self, command: list[str], env: Mapping[str, str], errlog=None, timeout: float = 30.0,
                 name: str = TOOLS_SERVER):
        self.command = command
        self.name = name
        self.env = dict(env)
        self.errlog = errlog
        self.timeout = timeout
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._stop: asyncio.Event | None = None
        self._session: Future | None = None
        self._client_session: ClientSession | None = None
        self._closed = False

    def __enter__(self) -> list[BaseTool]:
        return self.start()

    def __exit__(self, *exc) -> None:
        self.close()

    def start(self) -> list[BaseTool]:
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, name="mcp-client", daemon=True)
        self._thread.start()
        ready: Future = Future()
        self._session = asyncio.run_coroutine_threadsafe(self._run(ready), self._loop)
        try:
            tools = ready.result(timeout=self.timeout)
        except Exception as error:
            self.close()
            detail = str(error) or type(error).__name__
            raise MCPConnectionError(
                f"Impossibile avviare il {self.name} ({' '.join(self.command)}): {detail}", self.name) from error
        return [self._sync_tool(tool) for tool in tools]

    async def _run(self, ready: Future) -> None:
        self._stop = asyncio.Event()
        params = StdioServerParameters(command=self.command[0], args=self.command[1:], env=self.env)
        try:
            async with stdio_client(params, errlog=self.errlog or sys.stderr) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    self._client_session = session
                    # handle_tool_errors=False: un errore del server diventa ToolException, non un risultato
                    ready.set_result(await load_mcp_tools(session, handle_tool_errors=False))
                    await self._stop.wait()
        except BaseException as error:
            if not ready.done():
                ready.set_exception(error)
            raise

    def _sync_tool(self, tool: BaseTool) -> BaseTool:
        def call(**arguments) -> str:
            if self._closed:
                raise MCPConnectionError(f"La sessione con il {self.name} è chiusa.", self.name)
            pending = asyncio.run_coroutine_threadsafe(tool.ainvoke(arguments), self._loop)
            try:
                content = pending.result(timeout=self.timeout)
            except ToolException as error:
                raise ToolException(str(error)) from None
            except Exception as error:
                pending.cancel()
                detail = str(error) or type(error).__name__
                raise MCPConnectionError(f"Il {self.name} non risponde: {detail}", self.name) from error
            if isinstance(content, str):
                return content
            return "\n".join(block["text"] for block in content if block.get("type") == "text")

        return StructuredTool(name=tool.name, description=tool.description, args_schema=tool.args_schema, func=call)

    def _await_session(self, make_coroutine, error_class: type[Exception]):
        """Attende una chiamata sulla sessione condivisa e traduce gli errori.

        McpError di connessione, timeout e crash diventano MCPConnectionError; ogni altro McpError
        diventa error_class (rifiuto del server, la sessione resta utilizzabile).
        """
        if self._closed or self._client_session is None:
            raise MCPConnectionError(f"La sessione con il {self.name} è chiusa.", self.name)
        pending = asyncio.run_coroutine_threadsafe(make_coroutine(self._client_session), self._loop)
        try:
            return pending.result(timeout=self.timeout)
        except McpError as error:
            if error.error.code in CONNECTION_CODES:
                pending.cancel()
                raise MCPConnectionError(f"Il {self.name} non risponde: {error}", self.name) from error
            raise error_class(str(error)) from None
        except Exception as error:
            pending.cancel()
            detail = str(error) or type(error).__name__
            raise MCPConnectionError(f"Il {self.name} non risponde: {detail}", self.name) from error

    def ping(self) -> None:
        """Richiesta leggera sulla sessione aperta: MCPConnectionError se il server non risponde."""
        self._await_session(lambda session: session.send_ping(), MCPConnectionError)

    def read_resource(self, uri: str) -> str:
        """Legge una resource del server sulla stessa sessione dei tool e ne restituisce il testo."""
        result = self._await_session(lambda session: session.read_resource(AnyUrl(uri)), MCPResourceError)
        return "\n".join(item.text for item in result.contents if hasattr(item, "text"))

    def list_prompts(self) -> list[PromptInfo]:
        """Elenca i prompt del server; delle descrizioni degli argomenti resta la parte prima di FastMCP."""
        result = self._await_session(lambda session: session.list_prompts(), MCPPromptError)
        return [
            PromptInfo(
                prompt.name,
                prompt.description or "",
                tuple(
                    PromptArgument(
                        argument.name,
                        (argument.description or "").split("\n\n")[0],
                        bool(argument.required),
                    )
                    for argument in prompt.arguments or []
                ),
            )
            for prompt in result.prompts
        ]

    def get_prompt(self, name: str, arguments: dict[str, str]) -> list[tuple[str, str]]:
        """Compila un prompt sul server e restituisce (ruolo, testo) per ogni messaggio di testo."""
        try:
            result = self._await_session(lambda session: session.get_prompt(name, arguments), MCPPromptError)
        except MCPPromptError as error:
            prefix = f"Error rendering prompt '{name}': "
            message = str(error)
            raise MCPPromptError(message.removeprefix(prefix)) from None
        return [(m.role, m.content.text) for m in result.messages if getattr(m.content, "type", None) == "text"]

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._loop is None:
            return
        if self._stop is not None:
            self._loop.call_soon_threadsafe(self._stop.set)
        if self._session is not None:
            try:
                self._session.result(timeout=5)
            except Exception:
                pass
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=5)
