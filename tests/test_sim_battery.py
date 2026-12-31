"""La batteria di simulazioni passa, e cade quando si rimette un difetto gia' curato."""

from magicam import receiver, sim_battery


def test_every_scenario_passes():
    results = sim_battery.battery()
    assert len(results) == 9
    assert [r.name for r in results if not r.ok] == []


def test_the_battery_fails_on_a_cured_defect_put_back(monkeypatch):
    # difetto I (30/12): sullo stesso IP ogni porta nuova prendeva la camera a ogni posa
    monkeypatch.setattr(receiver, "STALE_AFTER_S", -1.0)
    res = sim_battery._run("two phones at once", sim_battery.two_phones)
    assert not res.ok and res.observed["takeovers"] > 50
