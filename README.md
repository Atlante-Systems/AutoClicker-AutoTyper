# AutoClicker / AutoTyper

A customizable Windows desktop app that repeats mouse clicks, a single key press, or typed text at a fixed interval. A global hotkey starts and stops the automation even when the app isn't focused.

## Features

- **Mouse click** — choose left, right, or middle button
- **Key press** — choose any character or named key (`enter`, `space`, `f5`, arrows, ...)
- **Type text** — types one character per interval, then repeats from the beginning
- **Interval** — configurable in milliseconds or seconds
- **Key hold** — press the key down for a chosen duration instead of tapping it; optionally hold *only while Shift is physically held*
- **Global start/stop hotkey** — click `Change...`, then hold modifiers and press the trigger key (Esc cancels)
- Action counter, always-on-top option, and automatic settings persistence (`settings.json`)

## Download

Grab the latest `AutoClicker-AutoTyper.exe` from the [Releases page](https://github.com/Atlante-Systems/AutoClicker-AutoTyper/releases). No Python install needed.

## Run

Double-click **`dist\AutoClicker-AutoTyper.exe`** after building, or the downloaded `.exe` — no Python install needed.

To run from source instead:

```powershell
pip install -r requirements.txt
python autoclicker.py
```

Or double-click `run.bat` (it installs `pynput` if missing, then launches the app).

`settings.json` is saved next to the `.exe` when running the packaged app, and next to `autoclicker.py` when running from source. Existing settings override the defaults.

## Build the .exe

Double-click **`build.bat`**, or run:

```powershell
python -m PyInstaller --onefile --noconsole --clean --name "AutoClicker-AutoTyper" --hidden-import=pynput.keyboard._win32 --hidden-import=pynput.mouse._win32 autoclicker.py
```

The executable is written to `dist\AutoClicker-AutoTyper.exe`.

## Default hotkey

`Ctrl + Alt + J` (unless changed and saved in `settings.json`)

## Notes

- Set an interval that your target application can keep up with. Very small values (under ~10 ms) may be unreliable.
- Simulated keystrokes are briefly ignored by the hotkey listener so the action key can't accidentally stop the app.
- With **Hold only while Shift is physically held** enabled, holding Shift changes the combo seen by the hotkey listener. Release Shift to use your normal start/stop hotkey, or rebind the hotkey without Shift.
- Holding a key relies on Windows key repeat for the continuous characters; the app presses and releases the key for exactly the duration you set.
- The app uses `pynput` for input simulation, so it works with normal Windows applications. It will not send input to elevated apps if this app itself is not elevated.

## License

Copyright (c) 2026 Atlante-Systems. All rights reserved.

Copying, modification, or redistribution is not permitted without prior written permission. See [LICENSE](LICENSE).
