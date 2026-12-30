"""Un Calibrate rifiutato deve arrivare al telefono: bit 4 dei flag delle stats, per qualche secondo.

L'app di oggi non conosce il bit e lo ignora (i flag sono un insieme di bit): resta compatibile.
"""

from linkhelp import A, bridge, pose

from magicam import maya_bridge, protocol
from magicam.protocol import Command, StatsFlag, StatsMessage


def stats_flags(b, r, monkeypatch) -> int:
    sent = []
    monkeypatch.setattr(r, "send_to_sender", lambda data: sent.append(data) or True)
    b._last_stats_sent = 0.0  # forza l'invio
    b._maybe_send_stats()
    msg = protocol.unpack(sent[-1])
    assert isinstance(msg, StatsMessage)
    return msg.flags


def test_a_refused_calibrate_from_the_phone_is_reported_in_the_stats(monkeypatch):
    b, r, _calls = bridge(monkeypatch)
    r._handle(pose(1, 1.0, ok=False), A, 0.0)
    b.handle_command(Command.CALIBRATE)
    assert stats_flags(b, r, monkeypatch) & StatsFlag.CALIBRATE_REFUSED


def test_an_accepted_calibrate_does_not_raise_the_flag(monkeypatch):
    b, r, _calls = bridge(monkeypatch)
    r._handle(pose(1, 1.0, ok=True), A, 0.0)
    b.handle_command(Command.CALIBRATE)
    flags = stats_flags(b, r, monkeypatch)
    assert not flags & StatsFlag.CALIBRATE_REFUSED and flags & StatsFlag.CALIBRATED


def test_the_flag_goes_away_by_itself_and_after_a_good_calibrate(monkeypatch):
    b, r, _calls = bridge(monkeypatch)
    r._handle(pose(1, 1.0, ok=False), A, 0.0)
    b.handle_command(Command.CALIBRATE)
    assert b._calibrate_refused_at is not None
    b._calibrate_refused_at -= maya_bridge.CALIBRATE_REFUSAL_SHOWN_S + 0.1  # come se fosse passato il tempo
    assert not stats_flags(b, r, monkeypatch) & StatsFlag.CALIBRATE_REFUSED
    b.handle_command(Command.CALIBRATE)  # rifiutato di nuovo
    assert stats_flags(b, r, monkeypatch) & StatsFlag.CALIBRATE_REFUSED
    r._handle(pose(2, 1.1, ok=True), A, 0.1)
    b.handle_command(Command.CALIBRATE)  # ora riesce: il rifiuto di prima non si mostra piu'
    assert not stats_flags(b, r, monkeypatch) & StatsFlag.CALIBRATE_REFUSED
