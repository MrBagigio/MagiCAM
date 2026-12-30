# Contributing to MagiCAM

Thank you for looking. MagiCAM is an alpha written by one person and tested on one setup, so the most useful
contribution right now is trying it somewhere else and saying what happened — including when it simply works.

Issues and pull requests are welcome in English or Italian. Code comments, the changelog and most of `docs/` are in
Italian; everything a user reads (panel, app, README, install guide) is in English.

## Run the tests

No Maya and no phone are needed for these.

```bash
python -m pip install -e ".[dev]"
ruff check .
ruff format --check .
mypy
pytest
```

Python 3.10 or 3.11 (the versions inside Maya 2024, 2025 and 2026). The package itself has no required dependency.

To see the receiver work without a phone:

```bash
python -m magicam.simulator --host 127.0.0.1 --port 9000 --traj circle
```

The files in `tests_maya/` are benches that run inside Maya. They are not part of `pytest`; each one says at the
top how to launch it. The iOS package has its own tests (`swift test` in `ios/Packages/MagiCAMCore`, on a Mac).

## Report a problem

Open an issue and include, as far as you can:

- Maya version and operating system; iPhone model and iOS version.
- How phone and computer are connected (same Wi-Fi, hotspot, cable to the router).
- What you did, what you expected, what happened.
- The text of the status line in the panel, and anything MagiCAM printed in the Script Editor.

If the camera does not move at all, first check the troubleshooting section of [`docs/INSTALL.md`](docs/INSTALL.md).

## How changes are made here

Two rules do most of the work, and pull requests are reviewed against them.

1. **Show the defect before fixing it.** A bug fix comes with a test that fails on the old code and passes on the
   new one. If the test passes on the old code, the suspicion was wrong: say so and drop it.
2. **A check must be able to fail.** A test of a feature also shows the opposite case: the valid value still works,
   the late packet is still dropped, the wrong scale makes the export test fail. A check that cannot go red proves
   nothing.

And one about words: **"measured" means it was run, with the number written down.** Everything else is "written, not
measured". Do not write that something works in a Maya version, on a phone or on a network where nobody ran it.

Practical points:

- One change per commit, with the reason in the message.
- A change in behaviour gets an entry at the top of `CHANGELOG.md`: what, what was measured, what was not, what
  stays open. Measurements made in Maya or on a phone go in `docs/MISURE.md`.
- The wire format lives in two places, `magicam/protocol.py` and `ios/Packages/MagiCAMCore`. A change to a field
  changes both, and the shared test vectors, in the same commit. See [`docs/PROTOCOL.en.md`](docs/PROTOCOL.en.md).
- No new required dependency in `magicam/`: it has to run in the Python that ships with Maya.
- Only `magicam/maya_bridge.py` and `magicam/ui/` may import Maya or Qt. The rest stays plain Python so it can be
  tested anywhere.

## What has not been measured

Before relying on any of these, assume it is untested. The up-to-date list is in the README; today it includes:

- Maya 2024 and 2025, macOS and Linux.
- The current build of the app on a real phone, and a take recorded with a real phone.
- Phone-to-screen latency.
- The receiver rules (restart, pairing, one active phone) with a real phone and real packet loss.
- The lens choice in the panel, inside Maya.
- The timecode in take metadata, inside Maya. It is derived from Maya timeline frame numbers: it is not genlock and
  it is not synced to any device.
- The USD export in an actual USD reader.

A report on any line of this list is a real contribution.

## License

By contributing you agree that your contribution is released under the [MIT license](LICENSE) of this project.
