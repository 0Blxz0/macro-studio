# Macro Studio

A mouse and keyboard macro recorder and player for Windows, built for games.
It records your input and replays it with the same timing, down to about a millisecond.

![Macro Studio main window](docs/screenshot.png)

## Features

**Recording and playback**
- Records keys, mouse buttons (including holds and drags), the scroll wheel and mouse movement.
- Plays back on a fixed schedule, so long macros don't drift. Typical timing error is under 1 ms.
- Two mouse modes:
  - **Game**: replays raw mouse movement, which is what games use for camera and aim.
  - **Desktop**: replays exact cursor positions, for clicking menus and buttons.
- Speed (0.25× to instant), loop count (or loop forever) and a delay between loops.
- If you stop partway through, any keys or buttons still held down are released.

**Hotkeys**
- Record, Play, Stop and Next chain step all have hotkeys. Each can be bound to any key or to a mouse side button.
- Hotkeys work while the game has focus, and they are never recorded into the macro.

**Chains**
- One recording can run as a series of steps, each typing a different character.
- Example: a macro that types `A` can run once for each of `2`–`9`, `0`, `a` and `A`–`Z`, one step per hotkey press.
- Shift is added or removed as needed. Ctrl, Alt and Win shortcuts in the recording are left alone.
- The Chain tab shows which steps are done, which is next and which are still to go. You can jump to any step, go back one or reset.

**Library**
- Search, rename, duplicate, import and export (`.json`) macros.
- Tick several macros to delete them in one go.
- The Timeline tab lists every event, and you can edit the delay before any one of them.

**Extras**
- A small recording and playback badge that stays on top of games.
- Options to keep the window on top and to minimize to the system tray.
- A one-click restart as administrator, for games that run elevated.
- **Experimental:** sends input to a chosen window in the background. Most games read the hardware directly and ignore it.

## Download and run

Build the exe yourself (see below), or run from source:

```powershell
python -m pip install -r requirements.txt
python main.py
```

Requires Windows 10 or 11 and Python 3.10 or newer. `run.bat` starts the app without a console window.

Your macros go in a `macros\` folder and your settings in `settings.json`, both next to the app. Neither is committed to git.

## Build the exe

```powershell
.\build_exe.bat
```

This uses PyInstaller to make a single `dist\MacroStudio.exe`. To update, replace the old exe with the new one. Your `macros\` folder and `settings.json` stay where they are.

## Default hotkeys

| Action           | Key |
|------------------|-----|
| Record           | F9  |
| Play             | F10 |
| Stop             | F11 |
| Next chain step  | F8  |

Change them in the **Hotkeys** tab.

## How it works

| Part | File | What it does |
|------|------|--------------|
| Input capture | `core/recorder.py` | Low-level keyboard and mouse hooks plus Raw Input, all on one thread with high-resolution timestamps. Input from other programs is ignored. |
| Playback | `core/player.py` | Sends scan-code `SendInput` events on a single precomputed schedule, from a time-critical thread with a 1 ms system timer. |
| Timing | `core/timing.py` | Sleeps until just before each event, then spins for the last ~1.5 ms. |
| Chains | `core/chain.py` | Finds the typed character in a recording and swaps it for each step's character. |
| Win32 bindings | `core/winapi.py` | ctypes structs and function signatures. |
| UI | `ui/` | PySide6 with a custom dark theme (`ui/theme.qss`) and custom-painted widgets. |

`design/` holds the HTML design mockups of the interface.

## Tests and tools

```powershell
python core\timing.py --selftest     # timer accuracy
python selftest.py                   # record and replay F13 end to end, reports timing error
python selftest_background.py        # background input into a test window
python inspect_macro.py file.json    # list a macro's events (without mouse movement)
python diagnose_game.py game.exe     # show a game's window class and whether it runs as admin
```

## Notes

- Games that run as administrator ignore input from programs that are not elevated. Use **Restart as admin** in that case.
- Use this only where macros are allowed. Many online games forbid automation in their terms of service.
