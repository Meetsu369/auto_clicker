# Timeline Overlay Auto Clicker

A Windows desktop automation tool built with Python and Tkinter featuring draggable screen target overlays, multi-step action timelines, and global hotkeys.

## Features

- **Action Types**: `Click`, `Hold`, `Rapid Click`, `Swipe`, and `Wait` (no-click waiting duration), with configurable duration, rapid-click interval, and per-step rest delay
- **Edit Previous Targets & Steps**: Drag markers on screen, right-click/double-click any marker, or double-click any timeline row (or click **EDIT**) to modify action type, coordinates, re-pick targets on screen, duration, interval, and rest delay
- **Floating Target Markers**: Always-on-top draggable reticles (`TargetMarker`) that switch to Win32 click-through (`WS_EX_TRANSPARENT`) while running
- **DPI-Aware Coordinates**: Uses Windows DPI awareness so Tkinter overlays and PyAutoGUI use matching physical screen pixel coordinates
- **Looping & Presets**: Run a fixed repeat count or infinite loops, and save/load action sequences as `.json` presets
- **Global Hotkeys & Safety**:
  - `F8` — Start / Stop execution
  - `ESC` — Emergency abort (releases mouse buttons and unlocks targets)
  - PyAutoGUI fail-safe enabled (move cursor to a screen corner to abort)

## Requirements

- Windows (uses Win32 APIs via `ctypes` for DPI awareness and click-through overlays)
- Python 3.x

Install dependencies:

```bash
pip install -r requirements.txt
```

## Usage

```bash
python autoclicker.py
```
