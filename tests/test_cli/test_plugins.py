"""The CLI's plug-in seam: what the core offers alone.

The core CLI finds its plug-ins through entry points (``pydexpi.cli_plugins`` for commands,
``pydexpi.patch_writers`` for ``diff --patch``). Without them it lists only its own commands,
and ``diff --patch`` says what it needs. What an installed plug-in adds is tested with that
plug-in.
"""

import logging
import re
from importlib import metadata

import pytest

pytest.importorskip("typer", reason="CLI tests require the 'cli' extra (pip install pydexpi[cli])")

from typer.testing import CliRunner

from pydexpi import cli

runner = CliRunner()

_ANSI = re.compile("\x1b\\[[0-9;]*m")

#: The core's own commands, in the order ``pydexpi --help`` lists them.
CORE_COMMANDS = [
    "info",
    "validate",
    "convert",
    "svg",
    "export-table",
    "export-graph",
    "diff",
    "git-projection",
]

#: A command name the core does not register.
NOT_A_CORE_COMMAND = "no-such-command"


def _names(app) -> list[str]:
    return [
        command.name or command.callback.__name__.replace("_", "-")
        for command in app.registered_commands
    ]


@pytest.fixture
def without_plugins(monkeypatch):
    """Nothing is installed under either entry-point group."""
    monkeypatch.setattr(cli, "discover_plugins", lambda group: [])


class TestWithoutThePlugins:
    def test_only_the_core_commands_are_registered(self, without_plugins):
        app = cli.build_app()
        assert _names(app) == CORE_COMMANDS
        help_text = _ANSI.sub("", runner.invoke(app, ["--help"]).output)
        for command in CORE_COMMANDS:
            assert re.search(rf"^\W*{command}\b", help_text, re.MULTILINE)
        assert not re.search(rf"^\W*{NOT_A_CORE_COMMAND}\b", help_text, re.MULTILINE)
        result = runner.invoke(app, [NOT_A_CORE_COMMAND, "--help"])
        assert result.exit_code == 2

    def test_diff_patch_exits_2_and_says_what_it_needs(self, without_plugins, reference_pid_xml):
        app = cli.build_app()
        old = str(reference_pid_xml)
        result = runner.invoke(app, ["diff", old, old, "--patch"])
        assert result.exit_code == 2
        assert "needs an installed patch writer" in result.stderr
        assert result.stdout == ""

    def test_diff_without_patch_still_works(self, without_plugins, reference_pid_xml):
        old = str(reference_pid_xml)
        result = runner.invoke(cli.build_app(), ["diff", old, old])
        assert result.exit_code == 0
        assert " modified" in result.stdout


class TestDiscovery:
    def test_a_broken_entry_point_is_skipped_with_a_warning(self, monkeypatch, caplog):
        good = metadata.EntryPoint("b_good", "json:dumps", cli.CLI_PLUGIN_GROUP)
        broken = metadata.EntryPoint(
            "a_broken", "pydexpi_no_such_module:register", cli.CLI_PLUGIN_GROUP
        )
        monkeypatch.setattr(cli.metadata, "entry_points", lambda group: [good, broken])
        with caplog.at_level(logging.WARNING, logger=cli.__name__):
            found = cli.discover_plugins(cli.CLI_PLUGIN_GROUP)
        assert [plugin.__name__ for plugin in found] == ["dumps"]
        (record,) = caplog.records
        assert record.levelno == logging.WARNING
        assert "a_broken" in record.getMessage()

    def test_discovery_is_ordered_by_name(self, monkeypatch):
        points = [
            metadata.EntryPoint(name, f"json:{attribute}", cli.CLI_PLUGIN_GROUP)
            for name, attribute in (("z", "dumps"), ("a", "loads"))
        ]
        monkeypatch.setattr(cli.metadata, "entry_points", lambda group: points)
        found = cli.discover_plugins(cli.CLI_PLUGIN_GROUP)
        assert [plugin.__name__ for plugin in found] == ["loads", "dumps"]


def test_a_broken_entry_point_is_reported_on_stderr(monkeypatch, capsys):
    broken = metadata.EntryPoint(
        name="broken", value="pydexpi_no_such_module:register", group=cli.CLI_PLUGIN_GROUP
    )
    monkeypatch.setattr(cli.metadata, "entry_points", lambda group: [broken])
    assert cli.discover_plugins(cli.CLI_PLUGIN_GROUP) == []
    assert "'broken'" in capsys.readouterr().err
