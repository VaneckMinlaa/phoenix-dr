"""Chaque commande doit mener à une fonction : un argument ne doit pas la masquer."""

import pytest

from phoenix_dr.__main__ import parser

COMMANDS = [
    "init", "storage", "install", "backup", "status", "disaster --yes", "recover --outage-at 2027-03-01T10:00:00Z",
    "drill --keep", "scenario effacement", "campaign --runs 2 --yes", "audit", "rewind --at 2027-03-01T10:00:00Z",
    "schedule start", "schedule check", "destroy --yes", "shell terraform version", "select --run r",
    "restore-files --run r --cluster c --backup b", "verify --run r --cluster c --backup b",
    "reject --run r --backup b --reason x", "repair --run r --cluster c",
    "kubeconfig --cluster c", "seed --cluster c", "storage-access",
]  # fmt: skip


@pytest.mark.parametrize("line", COMMANDS)
def test_command_reaches_a_function(line):
    assert callable(parser().parse_args(line.split()).action)
