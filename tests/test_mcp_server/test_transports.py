"""Network transports: per-connection sessions and the file-access policy."""

from __future__ import annotations

import gc
import json
import os
import shutil
import threading
import time
import tomllib

import pytest

pytest.importorskip(
    "mcp.server.mcpserver",
    reason="MCP server tests require the 'mcp' extra, mcp>=2.3 (pip install pydexpi[mcp])",
)

import anyio
from mcp.client import Client
from mcp.client._memory import InMemoryTransport  # SDK-private, like _tool_manager
from mcp.server.mcpserver import MCPServer
from mcp.shared.exceptions import MCPError
from mcp.types import UNSUPPORTED_PROTOCOL_VERSION

from pydexpi.mcp_server import SDK_REQUIREMENT, server as server_module
from pydexpi.mcp_server.access import FileAccess, FileAccessError
from pydexpi.mcp_server.server import create_server, file_access_for


def _tools(mcp):
    return {tool.name: tool.fn for tool in mcp._tool_manager._tools.values()}


def _call(mcp, name, **kwargs):
    return json.loads(_tools(mcp)[name](**kwargs))


class TestFileAccess:
    def test_unrestricted_resolves_against_the_working_directory(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        assert FileAccess.unrestricted().resolve("a.xml") == (tmp_path / "a.xml").resolve()

    def test_sandbox_resolves_relative_paths_against_its_root(self, tmp_path):
        access = FileAccess.sandboxed(tmp_path)
        assert access.resolve("sub/a.xml") == (tmp_path / "sub" / "a.xml").resolve()
        assert access.resolve(str(tmp_path / "a.xml")) == (tmp_path / "a.xml").resolve()

    @pytest.mark.parametrize("escape", ["../outside.xml", "sub/../../outside.xml"])
    def test_sandbox_refuses_dot_dot(self, tmp_path, escape):
        root = tmp_path / "root"
        root.mkdir()
        with pytest.raises(FileAccessError, match="outside"):
            FileAccess.sandboxed(root).resolve(escape)

    def test_sandbox_refuses_an_absolute_path_elsewhere(self, tmp_path, reference_xml_path):
        with pytest.raises(FileAccessError, match="outside"):
            FileAccess.sandboxed(tmp_path).resolve(str(reference_xml_path))

    def test_sandbox_refuses_a_symlink_out(self, tmp_path):
        root = tmp_path / "root"
        root.mkdir()
        outside = tmp_path / "secret.xml"
        outside.write_text("<x/>")
        try:
            os.symlink(outside, root / "link.xml")
        except (OSError, NotImplementedError):
            pytest.skip("creating symlinks is not permitted here")
        with pytest.raises(FileAccessError, match="outside"):
            FileAccess.sandboxed(root).resolve("link.xml")

    def test_sandbox_root_must_exist(self, tmp_path):
        with pytest.raises(NotADirectoryError):
            FileAccess.sandboxed(tmp_path / "missing")

    def test_disabled_refuses_everything(self, tmp_path):
        with pytest.raises(FileAccessError, match="--file-root"):
            FileAccess.disabled().resolve(str(tmp_path / "a.xml"))


class TestPolicyPerTransport:
    def test_stdio_without_root_is_unrestricted(self):
        assert file_access_for("stdio", None) == FileAccess.unrestricted()

    @pytest.mark.parametrize("transport", ["sse", "streamable-http"])
    def test_network_without_root_is_disabled(self, transport):
        assert not file_access_for(transport, None).enabled

    @pytest.mark.parametrize("transport", ["stdio", "sse", "streamable-http"])
    def test_a_root_always_confines(self, transport, tmp_path):
        assert file_access_for(transport, tmp_path).root == tmp_path.resolve()


class TestFileToolsUnderASandbox:
    @pytest.fixture()
    def sandboxed(self, tmp_path, reference_xml_path):
        shutil.copy(reference_xml_path, tmp_path / "pid.xml")
        mcp, _ = create_server(FileAccess.sandboxed(tmp_path))
        return mcp, tmp_path

    def test_load_and_save_inside_the_root(self, sandboxed):
        mcp, root = sandboxed
        loaded = _call(mcp, "load_dexpi_xml_file", path="pid.xml", include_graphml=False)
        assert loaded["equipment_count"] == 5
        saved = _call(mcp, "save_model", path="out.json")
        assert (root / "out.json").is_file()
        # Relative to the root: a network client does not learn where the server keeps files.
        assert saved["path"] == "out.json"

    def test_reading_outside_the_root_is_denied(self, sandboxed, reference_xml_path):
        mcp, _ = sandboxed
        result = _call(mcp, "load_dexpi_xml_file", path=str(reference_xml_path))
        assert result["error_code"] == "access_denied"

    def test_writing_outside_the_root_is_denied(self, sandboxed):
        mcp, root = sandboxed
        _call(mcp, "load_dexpi_xml_file", path="pid.xml", include_graphml=False)
        result = _call(mcp, "save_model", path="../escaped.json")
        assert result["error_code"] == "access_denied"
        assert not (root.parent / "escaped.json").exists()

    def test_disabled_file_tools(self, reference_xml_path):
        mcp, _ = create_server(FileAccess.disabled())
        result = _call(mcp, "load_dexpi_xml_file", path=str(reference_xml_path))
        assert result["error_code"] == "access_denied"
        assert "--file-root" in result["message"]
        # Content-based loading is unaffected.
        loaded = _call(
            mcp,
            "load_dexpi_xml",
            xml_content=reference_xml_path.read_text(encoding="utf-8"),
            include_graphml=False,
        )
        assert loaded["equipment_count"] == 5


@pytest.fixture
def anyio_backend():
    return "asyncio"


def _connect(server, era):
    """A client over in-memory JSON-RPC streams, as over stdio or SSE, in either protocol era.

    ``Client(server)`` would dispatch the 2026-07-28 era in process, one exchange per request,
    as over HTTP, which a per-connection server refuses (see the sessionless test below).
    """
    return Client(InMemoryTransport(server), mode="legacy" if era == "handshake" else "auto")


@pytest.mark.anyio
@pytest.mark.parametrize("era", ["handshake", "2026-07-28"])
async def test_each_connection_has_its_own_session(reference_xml_path, era):
    """Two clients of one server: what one loads, the other cannot see.

    A 2026-07-28 stream gives every request a ``Connection`` of its own; the session is the
    stream's, so what one call loads is there for the next.
    """
    server, sessions = create_server(FileAccess.unrestricted(), per_connection=True)
    async with (
        _connect(server, era) as alice,
        _connect(server, era) as bob,
    ):
        expected = "2025" if era == "handshake" else "2026-07-28"
        assert alice.session.protocol_version.startswith(expected)
        await alice.call_tool(
            "load_dexpi_xml_file", {"path": str(reference_xml_path), "include_graphml": False}
        )
        alice_models = json.loads((await alice.call_tool("list_loaded_models", {})).content[0].text)
        bob_models = json.loads((await bob.call_tool("list_loaded_models", {})).content[0].text)
        bob_summary = json.loads((await bob.call_tool("get_model_summary", {})).content[0].text)
        assert len(alice_models) == 1
        assert bob_models == []
        assert bob_summary["error_code"] == "no_active_model"
        assert sessions.connection_count == 2

    # A closed connection's models are released with it.
    await anyio.sleep(0)
    gc.collect()
    assert sessions.connection_count == 0


def test_outside_a_request_one_fallback_session_is_used(reference_xml_path):
    mcp, sessions = create_server(FileAccess.unrestricted())
    _call(mcp, "load_dexpi_xml_file", path=str(reference_xml_path), include_graphml=False)
    assert len(sessions.list_models()) == 1
    assert sessions.connection_count == 0


@pytest.mark.anyio
async def test_a_stdio_server_has_one_session_whatever_the_era(reference_xml_path):
    """One client per process: 2026-07-28 dispatch, one exchange per request, keeps the model
    between calls."""
    server, sessions = create_server(FileAccess.unrestricted())
    async with Client(server) as client:
        assert client.session.protocol_version == "2026-07-28"
        await client.call_tool(
            "load_dexpi_xml_file", {"path": str(reference_xml_path), "include_graphml": False}
        )
        summary = json.loads((await client.call_tool("get_model_summary", {})).content[0].text)
    assert summary["equipment_count"] == 5
    assert sessions.connection_count == 0


@pytest.mark.anyio
async def test_a_sessionless_request_is_refused_naming_the_handshake_versions():
    """A per-connection server cannot serve the 2026-07-28 era over HTTP, one exchange per
    request: -32022 names the versions it serves, which a client in mode="auto" falls back to."""
    server, _ = create_server(per_connection=True)
    async with Client(server, mode="2026-07-28") as client:
        with pytest.raises(MCPError) as exc_info:
            await client.call_tool("list_loaded_models", {})
    assert exc_info.value.error.code == UNSUPPORTED_PROTOCOL_VERSION
    supported = exc_info.value.error.data["supported"]
    assert supported
    assert not any(version.startswith("2026") for version in supported)


def _per_connection(server):
    (middleware,) = (
        m for m in server.middleware if isinstance(m, server_module._RequestMiddleware)
    )
    return middleware.sessions.per_connection


class TestMain:
    @pytest.fixture()
    def ran(self, monkeypatch):
        """Record what main() would run instead of serving."""
        calls = []

        def fake_run(self, transport="stdio", **kwargs):
            calls.append((self, transport, kwargs))

        monkeypatch.setattr(MCPServer, "run", fake_run)
        return calls

    def test_stdio_is_the_default_and_prints_nothing(self, ran, capsys):
        server_module.main([])
        ((server, transport, kwargs),) = ran
        assert transport == "stdio"
        assert kwargs == {}
        assert not _per_connection(server)
        assert capsys.readouterr().out == ""

    def test_network_transport_announces_itself_on_stderr(self, ran, capsys):
        server_module.main(["--transport", "streamable-http", "--port", "8123"])
        ((server, transport, kwargs),) = ran
        assert transport == "streamable-http"
        assert kwargs["host"] == "127.0.0.1"
        assert kwargs["port"] == 8123
        assert kwargs["max_sessions"] == server_module.MAX_SESSIONS
        # The SDK's own default, passed explicitly so that docs/mkdocs/mcp.md stays true.
        assert kwargs["session_idle_timeout"] == server_module.SESSION_IDLE_TIMEOUT == 30 * 60
        assert _per_connection(server)
        captured = capsys.readouterr()
        assert captured.out == ""
        assert "file tools disabled" in captured.err

    def test_file_root(self, ran, capsys, tmp_path):
        server_module.main(["--transport", "sse", "--file-root", str(tmp_path)])
        assert "confined to" in capsys.readouterr().err

    def test_a_missing_file_root_is_a_usage_error(self, ran, tmp_path):
        with pytest.raises(SystemExit) as exc_info:
            server_module.main(["--file-root", str(tmp_path / "missing")])
        assert exc_info.value.code == 2
        assert ran == []

    def test_sse_gets_the_host_and_port(self, ran):
        server_module.main(["--transport", "sse", "--port", "8124"])
        ((server, transport, kwargs),) = ran
        assert (transport, kwargs) == ("sse", {"host": "127.0.0.1", "port": 8124})
        assert _per_connection(server)

    def test_loopback_hosts_get_dns_rebinding_protection(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        mcp.streamable_http_app(host="127.0.0.1")
        assert mcp.session_manager.security_settings.enable_dns_rebinding_protection


class TestSandboxHardening:
    """Findings of a security review."""

    @pytest.mark.parametrize(
        "path",
        [
            r"\\10.255.255.1\share\x.xml",
            "//10.255.255.1/share/x.xml",
            r"\\?\C:\x.xml",
            r"\\.\PhysicalDrive0",
        ],
    )
    def test_network_and_device_paths_are_refused_without_touching_them(self, tmp_path, path):
        """Resolving a UNC path on Windows would connect to that host first (NTLM leak, stall)."""
        started = time.perf_counter()
        with pytest.raises(FileAccessError):
            FileAccess.sandboxed(tmp_path).resolve(path)
        assert time.perf_counter() - started < 1.0

    @pytest.mark.parametrize(
        "path", ["CON", "nul.xml", "sub/COM1.xml", "LPT9", "a.xml:stream", "CONOUT$"]
    )
    def test_device_names_and_streams_are_refused(self, tmp_path, path):
        with pytest.raises(FileAccessError, match="not an allowed file name"):
            FileAccess.sandboxed(tmp_path).resolve(path)

    def test_a_nul_byte_is_refused(self, tmp_path):
        with pytest.raises(FileAccessError, match="NUL"):
            FileAccess.sandboxed(tmp_path).resolve("a\0b.xml")

    def test_tilde_is_an_ordinary_character_in_a_sandbox(self, tmp_path):
        assert (
            FileAccess.sandboxed(tmp_path).resolve("~draft.xml")
            == (tmp_path / "~draft.xml").resolve()
        )

    def test_paths_are_shown_relative_to_the_root(self, tmp_path):
        access = FileAccess.sandboxed(tmp_path)
        assert access.display(access.resolve("sub/a.xml")) == "sub/a.xml"
        assert str(tmp_path) not in access.display(access.resolve("a.xml"))

    def test_a_junction_out_of_the_root_is_refused(self, tmp_path):
        """Junctions need no privilege on Windows; the symlink test above skips there."""
        winapi = pytest.importorskip("_winapi")
        root = tmp_path / "root"
        root.mkdir()
        outside = tmp_path / "outside"
        outside.mkdir()
        winapi.CreateJunction(str(outside), str(root / "j"))
        with pytest.raises(FileAccessError, match="leads outside"):
            FileAccess.sandboxed(root).resolve("j/a.xml")

    def test_save_replaces_a_hard_link_instead_of_writing_through_it(
        self, tmp_path, reference_xml_path
    ):
        root = tmp_path / "root"
        root.mkdir()
        outside = tmp_path / "outside.json"
        outside.write_text("original", encoding="utf-8")
        try:
            os.link(outside, root / "linked.json")
        except OSError:
            pytest.skip("hard links are not supported here")
        mcp, _ = create_server(FileAccess.sandboxed(root))
        _call(
            mcp,
            "load_dexpi_xml",
            xml_content=reference_xml_path.read_text(encoding="utf-8"),
            include_graphml=False,
        )
        saved = _call(mcp, "save_model", path="linked.json", overwrite=True)
        assert saved["path"] == "linked.json"
        assert outside.read_text(encoding="utf-8") == "original"
        assert (root / "linked.json").stat().st_size == saved["bytes"]

    def test_the_library_default_is_no_file_access(self, reference_xml_path):
        mcp, _ = create_server()
        result = _call(mcp, "load_dexpi_xml_file", path=str(reference_xml_path))
        assert result["error_code"] == "access_denied"

    def test_oversized_files_are_refused(self, tmp_path, reference_xml_path, monkeypatch):
        from pydexpi.mcp_server.tools import loading

        monkeypatch.setattr(loading, "MAX_DOCUMENT_BYTES", 1000)
        shutil.copy(reference_xml_path, tmp_path / "pid.xml")
        mcp, _ = create_server(FileAccess.sandboxed(tmp_path))
        result = _call(mcp, "load_dexpi_xml_file", path="pid.xml")
        assert result["error_code"] == "invalid_parameter"


class TestSessionLimits:
    def test_a_session_holds_a_bounded_number_of_models(self, monkeypatch, reference_xml_path):
        from pydexpi.mcp_server import session

        monkeypatch.setattr(session, "MAX_MODELS_PER_SESSION", 2)
        mcp, _ = create_server()
        content = reference_xml_path.read_text(encoding="utf-8")

        def load():
            return _call(mcp, "load_dexpi_xml", xml_content=content, include_graphml=False)

        load()
        load()
        assert load()["error_code"] == "session_full"
        _call(mcp, "clear_models")
        assert "model_id" in load()

    def test_a_network_server_has_no_fallback_session(self):
        _, sessions = create_server(per_connection=True)
        with pytest.raises(RuntimeError, match="outside a client connection"):
            sessions.list_models()


@pytest.mark.anyio
@pytest.mark.parametrize("per_connection", [False, True])
async def test_tool_calls_run_one_at_a_time(per_connection):
    """The SDK runs sync tools on worker threads; calls sent together must not use a model on
    several threads at once."""
    server, _ = create_server(per_connection=per_connection)
    guard = threading.Lock()
    running, peak = 0, 0

    @server.tool()
    def probe() -> str:
        nonlocal running, peak
        with guard:
            running += 1
            peak = max(peak, running)
        time.sleep(0.05)
        with guard:
            running -= 1
        return "ok"

    era = "2026-07-28" if per_connection else "handshake"
    client = _connect(server, era) if per_connection else Client(server)
    async with client, anyio.create_task_group() as group:
        for _ in range(4):
            group.start_soon(client.call_tool, "probe", {})
    assert peak == 1


@pytest.mark.anyio
async def test_another_sessions_model_id_is_not_found(reference_xml_path):
    server, _ = create_server(FileAccess.unrestricted(), per_connection=True)
    async with (
        _connect(server, "handshake") as alice,
        _connect(server, "handshake") as bob,
    ):
        loaded = await alice.call_tool(
            "load_dexpi_xml_file", {"path": str(reference_xml_path), "include_graphml": False}
        )
        model_id = json.loads(loaded.content[0].text)["model_id"]
        by_tool = await bob.call_tool("get_model_summary", {"model_id": model_id})
        by_resource = await bob.read_resource(f"dexpi://models/{model_id}/summary")
    assert json.loads(by_tool.content[0].text)["error_code"] == "model_not_found"
    assert json.loads(by_resource.contents[0].text)["error_code"] == "model_not_found"


def test_the_extra_pins_the_sdk_the_server_is_written_for(repo_root):
    """The guard in server.py names SDK_REQUIREMENT; the extra must install the same range."""
    pyproject = tomllib.loads((repo_root / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["optional-dependencies"]["mcp"] == [SDK_REQUIREMENT]
