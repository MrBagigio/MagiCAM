# Installing MagiCAM

MagiCAM has two parts: a panel inside Autodesk Maya and an app on the iPhone. Both must be on the same local network.

## What has been tested, and what has not

| | Status |
|---|---|
| Maya 2026 on Windows (Python 3.11, PySide6) | measured with a simulated phone on the same computer, see [`MISURE.md`](MISURE.md): install, panel, every status, takes, viewfinder, QR key |
| Maya 2025 (Python 3.11, PySide6) | written for it, **not tested** |
| Maya 2024 (Python 3.10, PySide2) | written for it, **not tested** |
| Maya on macOS or Linux | **not tested** |
| Drag-and-drop installer (`install_magicam.py`) | measured in Maya 2026 by calling the Maya function that handles a dropped file; **not tested with an actual mouse drag** |
| iPhone app with English texts | written; builds in CI, **not tested on a phone** |

What "written for it" means: the package runs its tests on Python 3.10 and 3.11, the Qt import picks PySide6 or
PySide2, and the Maya commands it calls exist in all three versions. Nobody has opened the panel in Maya 2024 or 2025
yet. If you do, please open an issue and say what happened, including when it simply works.

## 1. Maya — one step

1. Download this repository (green **Code** button, **Download ZIP**, then unzip) or clone it. Put the folder where
   it can stay: the shelf button runs MagiCAM from that folder.
2. Drag the file **`install_magicam.py`** from the folder into the Maya viewport.

A message tells you which shelf got the **MagiCAM** button (the *Custom* shelf if you have one, otherwise the shelf
you are looking at). Press the button to open the panel.

What the installer changes: it copies one icon into your Maya `prefs/icons` folder, adds one button to one shelf and
saves that shelf, after making a backup copy of the shelf file next to it (`shelf_<name>.mel.bak_magicam_<date>`).
Nothing else is written.

- **Update:** replace the folder with the new version and drag `install_magicam.py` in again. The button is updated,
  not duplicated.
- **Moved the folder?** Drag `install_magicam.py` in again from the new place.
- **Uninstall:** right-click the MagiCAM shelf button, *Delete*. Then delete the folder.

### If dragging does nothing

Run this once in the Script Editor (Python tab), with your own path:

```python
import sys
sys.path.insert(0, r"C:\path\to\MagiCAM")

from magicam.ui.shelf import install
install("Custom")
```

### Optional: automatic discovery

Without it you type the computer's IP address on the phone, which always works. To let the phone find the computer
by itself, Maya's Python needs the `zeroconf` package, which Maya does not ship:

```
mayapy -m pip install zeroconf
```

## 2. iPhone

The app is not on the App Store. The *iOS* workflow on GitHub Actions builds an **unsigned** `.ipa`, attached to each
run as `MagiCAM-unsigned-ipa` (you need to be signed in to GitHub to download it).

- **With a Mac:** run `xcodegen generate` in `ios/`, open the project in Xcode, set your team and signing, and run it
  on the phone.
- **Without a Mac:** sign and install the `.ipa` with a sideloading tool. Sideloadly worked for the author; AltServer
  1.8.0 on Windows did not. These are third-party tools that ask for an Apple ID: decide whether you trust them.

With a free Apple ID the app stops opening after 7 days and has to be installed again.

## 3. First connection

1. In Maya, press the **MagiCAM** shelf button. Choose a camera that has no animation, or press **New**. Press
   **Start**. The panel shows the computer's address, the port and a 6-digit code.
2. In the app, type the address in **Host**, the port (9000) and the code. Press **Start**.
3. The light at the top of the panel turns amber: *connected · press Calibrate*. Point the phone where the shot
   should begin and press **Calibrate**. The light turns green: *live*.
4. Press **Rec**. Maya plays the timeline once; the take ends with the timeline or when you press **Stop**. The keys
   go onto a new camera in the `magicam_takes_grp` group.

## If no poses arrive

The panel stays on *waiting for the phone*.

- The phone and the computer must be on the same network, and guest Wi-Fi networks often block devices from seeing
  each other.
- Allow incoming UDP on port 9000 in the computer's firewall (on Windows: *Windows Defender Firewall → Allow an
  app*, `maya.exe`, private networks).
- Turn off any VPN on the computer and on the phone.
- The code in the app must be the one shown on the panel now: it changes every time the panel is opened.

## Try it without Maya or a phone

```
pip install -e ".[dev]"
pytest
python -m magicam.simulator --host 127.0.0.1 --port 9000 --traj circle
```

`magicam-sim` is a simulated phone: with the panel running in Maya on the same computer, it moves the camera in a
circle. Untick **Required** next to the code first, because the simulator does not send one.
