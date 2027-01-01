# MagiCAM

Pick up your iPhone and direct a 3D scene in Autodesk Maya as if you were holding the film camera: walk through the
set, find the framing, press REC. Every take is recorded as a new camera. It is meant for short films, music videos
and previs, where a small team wants handheld camera work without a motion capture stage.

The app tracks the phone with ARKit and sends its position and rotation over the local network; a panel inside Maya
applies them to a camera and records takes as keyframes.

**Status: alpha.** It works on the author's setup and has not been installed by anyone else yet. What has been measured,
and what has not, is listed below. If you try it, an issue saying what happened is the most useful thing you can send.

## What it does

- Moves a Maya camera live from the phone, relative to where you pressed *Calibrate*. The horizon stays level
  however you hold the phone: *Calibrate* takes position and heading, the tilt is always the phone's own.
- Turn the phone sideways for the director view: the Maya camera as large as the screen allows, with REC, Freeze,
  Calibrate and lenses at the sides. It warns about low light, few details, moving too fast, and a phone rotated
  after *Calibrate*. Run in the iPhone simulator with fake poses and light, not on a real iPhone.
- Freeze and release, recenter, height and dolly locks, motion scale from 0.1x to 10x, without jumps.
- Records takes against the Maya timeline and writes each one on its own new camera, at the scene frame rate.
- Refines each take when you stop: the camera is recomputed knowing what came next, so the keys have no filter delay
  and short Wi-Fi gaps follow a curve. The live camera stays in the take file, and the option can be turned off.
- Keeps the shot going when ARKit suddenly corrects its position while tracking is normal (at 60 Hz, jumps
  above about 7 cm or 10 degrees). The thresholds are estimates until they are checked on recordings from a real phone.
- Holds the camera still when tracking or Wi-Fi drops, then resumes from there.
- Pairs with a 6-digit code, so another phone on the same network cannot move your camera.
- Includes a simulated phone, so the receiver can be tried without an iPhone or Maya.

## Related work

MagiCAM is not the first tool of this kind. [VirtuCamera](https://github.com/theweirdbyte/VirtuCamera-Maya) by
The Weird Byte is an established app for iOS and Android with a Maya plug-in.
What is different here: the phone app, the network protocol and the Maya side are all in this repository under the MIT
license, so each part can be read, changed and reused.

## What has been tested

| | Result |
|---|---|
| Real iPhone (iOS 26) to Maya 2026, home Wi-Fi, one short session, October 2026 build | camera follows at 30 Hz; 78 of 327 poses lost in one 10 s window, then 0 of 630 in 20 s |
| Simulated phone to Maya 2026, 60 Hz for 60 s, same PC | 3600 of 3600 poses received |
| Simulated phone to Maya camera, same PC, delay | median 8.7 ms, 95th percentile 16.4 ms |
| Recording on the timeline, one camera per take | measured in Maya 2026 with the simulated phone |
| Viewfinder, lens choice, QR key and take recovery after a killed Maya | measured in Maya 2026 with the simulated phone (31 December 2026): 1 m of phone travel gives 100 cm of camera, about 22 viewfinder images per second at 960 pixels wide, 0 of 1320 poses lost on the same PC |
| Simulated 20 s handheld walk (steps, pans, tilt, crouch) recorded in Maya 2026 | keys within 0.1 cm and 0.1 degrees of the exact path, 0.5 and 0.5 on simulated weak Wi-Fi; the live camera stays within 2 cm and 2 degrees. The simulated poses have no tracking error: with 2 mm and 0.2 degrees of added noise, outside Maya, the keys stay within 1 cm and 1 degree |
| Installer and English panel, every status and one take | measured in Maya 2026 with the simulated phone |

**Not tested yet:**

- recording a take with a real phone;
- the current build on a real phone: the session above used the October build, before the texts became English and
  the app identifier changed;
- phone-to-screen latency (the clocks of phone and PC cannot be compared yet);
- how long the Wi-Fi loss bursts last;
- Maya 2024 and 2025: the code is written for them, nobody has run it there;
- macOS and Linux;
- dragging the installer with an actual mouse (the test calls the Maya function that handles a dropped file);
- the 60 fps video format, and the large status banner and REC button on a device;
- the app on a real iPhone with the QR key: in CI the real app runs in the iOS simulator with a fake pose source
  and talks to the real Python receiver (pairing code and signed session, fake key), but ARKit, the camera reading
  the QR, a real network and Maya are not part of that run;
- the receiver rules added in December (app restart, pairing during packet loss, one active phone): tested with
  built packets and local sockets, not with a real phone;
- the timecode in take metadata, inside Maya;
- the USD export in a USD reader.

The full log, in Italian, is in [`docs/MISURE.md`](docs/MISURE.md).

## Requirements

- Autodesk Maya 2026 on Windows. Maya 2024 and 2025 are targeted (PySide2 and PySide6, Python 3.10 and 3.11) and untested.
- An iPhone or iPad with ARKit and iOS 15 or later.
- Phone and computer on the same local network.

## Install

Full instructions and troubleshooting: [`docs/INSTALL.md`](docs/INSTALL.md).

### 1. Maya

Download the source zip of the newest 2.0 alpha from the [releases page](https://github.com/MrBagigio/MagiCAM/releases), or clone this repository, then drag **`install_magicam.py`** from the folder into the Maya viewport.
A MagiCAM button appears on a shelf (*Custom* if you have it), and a backup of the shelf file is kept.

If dragging does nothing, run this once in the Script Editor (Python tab), with your own path:

```python
import sys
sys.path.insert(0, r"C:\path\to\MagiCAM")

from magicam.ui.shelf import install
install("Custom")
```

### 2. iPhone

The app is not on the App Store. An **unsigned** `.ipa` is attached to the 2.0 alpha on the [releases page](https://github.com/MrBagigio/MagiCAM/releases).
Newer builds are attached to each run of the *iOS* workflow as `MagiCAM-unsigned-ipa` (sign in to GitHub to download).
Do not use the January 2026 releases: they are the old app and do not work with this version.

- **With a Mac:** run `xcodegen generate` in `ios/`, open the project in Xcode, set your team and signing, and run it.
- **Without a Mac:** sign and install the `.ipa` with a sideloading tool. Sideloadly worked for the author; AltServer 1.8.0
  on Windows did not. These are third-party tools that ask for an Apple ID: decide whether you trust them.

With a free Apple ID the app stops opening after 7 days and has to be installed again.

## Use

1. Press the MagiCAM shelf button. Pick a camera without animation, or press *New*, then *Start*.
2. In the app, type the computer's IP address, the port (9000) and the code shown on the panel, then start sending.
3. Point the phone where you want the shot to start and press *Calibrate*. The camera keeps its position and
   heading and takes the phone's real tilt; if you turn the phone from portrait to landscape, calibrate again.
4. Press *Rec*. Maya plays the timeline once and the take ends with it.

If no poses arrive, check that the firewall allows incoming UDP on port 9000 and that no VPN is active on either device.

## Known limits

- The IP address is typed by hand unless `zeroconf` is installed in Maya's Python, which Maya does not ship.
- The focal length is the one you set in Maya, unless you pick *Lens: from the phone* in the panel. The choice is
  written and tested outside Maya; the control itself has not been tried in Maya yet.
- The viewfinder (what the Maya camera sees, on the phone) is measured in Maya 2026 with a simulated phone on the
  same PC, **not on a real iPhone or a real Wi-Fi yet**. It is off until you tick *Viewfinder on the phone* in the
  panel, and a viewport must be looking through the camera.
- Only one phone moves the camera at a time. A second one takes over after the first has been silent for 3 seconds.
- Someone who forges the phone's address and keeps sending wrong codes can keep the real phone from pairing.
- A take is written next to the others while it is recorded; if Maya dies, the next Start turns what was
  written into a take (at most half a second is lost). Not yet tried with a real Maya crash.
- Poses travel unencrypted, and the limit on wrong pairing codes is per IP address, so someone who forges addresses
  on your network can get around it. Use it on a network you trust.
- The figure the app labels *Extra delay (not latency)* is how much later the last pose arrived than the most punctual
  recent one. A constant delay reads as zero.

## Export a take to USD

Every take is saved as a `.magicam.json` file in a `magicam_takes` folder next to the scene. It can be written out
as a USD text file with one camera, its position and focal length per frame:

```bash
python -m magicam.usd_export shot.magicam.json shot.usda --focal-mm 35
```

The file is in centimetres, Y up, at the frame rate of the take; without `--focal-mm` it uses the phone's lens.
It also carries the take's timecode, which is computed from Maya timeline frame numbers: it is not genlock and not
synced to any device. The numbers in the file are checked against the take by the tests; the file has **not been
opened in a USD reader** yet.

## Record what the phone sends

Tick *Record raw phone data* in the panel to write every pose, with its arrival time, to a `.magicam.raw` file next to
the takes. It holds no images, network addresses or codes. Then:

```bash
python -m magicam.blackbox raw_20270108_101500.magicam.raw
```

prints pose rate, losses, longest gap, tracking jitter while the phone is still, and jumps. `magicam.blackbox.replay`
runs the same recording through the real receiver and session again, which is how the filter will be tuned.

## Try it without Maya or a phone

```bash
pip install -e ".[dev]"
pytest
python -m magicam.simulator --host 127.0.0.1 --port 9000 --traj circle
python -m magicam.fake_phone --host 127.0.0.1 --port 9000 --code 123456 --calibrate
python -m magicam.sim_battery   # fourteen network scenarios with a simulated phone, no Maya, no iPhone
```

## How it is organised

| Path | Content |
|---|---|
| `magicam/` | receiver, pose maths, filter, takes, Maya bridge and panel (Python, no required dependencies) |
| `ios/` | SwiftUI app and `MagiCAMCore`, the protocol in plain Swift with its own tests |
| `tests/`, `tests_maya/` | tests that run anywhere, and benches that run inside Maya |
| `docs/` | [install](docs/INSTALL.md) and [protocol summary](docs/PROTOCOL.en.md) in English; [protocol](docs/PROTOCOL.md), [conventions](docs/CONVENZIONI.md), measurements and work plan in Italian |
| `legacy/` | the January 2026 prototype, kept for reference and not maintained |

Version 2 was written with Claude Code. The method is in the changelog: each entry says what was measured and what was not.

## Contributing

Issues and pull requests are welcome in English or Italian. Reports from other Maya versions, phones and networks help
most. Before a pull request, run `ruff check .`, `ruff format --check .`, `mypy` and `pytest`.
How changes are made and reviewed is in [`CONTRIBUTING.md`](CONTRIBUTING.md).

## License

[MIT](LICENSE). Maya is a trademark of Autodesk; iPhone and ARKit are trademarks of Apple. This project is not affiliated
with either company.
