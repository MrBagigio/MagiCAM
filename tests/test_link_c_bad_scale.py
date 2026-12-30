"""C: SCALE_SET con 0, negativo o enorme dalla rete non deve fermare il ponte: rifiutato e contato."""

import pytest
from linkhelp import A, bridge, command

from magicam.protocol import Command, CommandMessage


@pytest.mark.parametrize("bad", [0.0, -1.0, 1e-9, 1e9])
def test_invalid_scale_from_the_network_is_rejected_and_counted(monkeypatch, bad):
    b, r, _calls = bridge(monkeypatch)
    r._handle(command(Command.SCALE_SET, value=bad), A, 0.0)
    b.tick()
    assert b.fault is None
    assert b.session.scale == 1.0
    assert r.stats.rejected == 1 and r.stats.commands == 0


def test_valid_scale_from_the_network_still_applies(monkeypatch):
    b, r, _calls = bridge(monkeypatch)
    r._handle(command(Command.SCALE_SET, value=2.5), A, 0.0)
    b.tick()
    assert b.fault is None and b.session.scale == 2.5 and r.stats.commands == 1


def test_invalid_scale_reaching_the_bridge_does_not_stop_it(monkeypatch):
    # seconda linea: anche se un comando non valido arrivasse al ponte (UI, altra via), il tick non si ferma
    b, _r, _calls = bridge(monkeypatch)
    b._commands.append(CommandMessage(1, 0.0, Command.SCALE_SET, 0, -3.0))
    b.tick()
    assert b.fault is None and b.session.scale == 1.0 and b.rejected_commands == 1
