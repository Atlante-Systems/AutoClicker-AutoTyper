"""AutoClicker / AutoTyper - a small customizable desktop automation tool.

Actions (repeat until stopped):
  * Mouse click with a selectable button
  * A single selectable key press
  * One character at a time from a text string

A global hotkey starts and stops the automation, even when the window is not focused.

Requires: pip install -r requirements.txt
"""

from __future__ import annotations

import json
import os
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Any, Callable

from pynput import keyboard, mouse

APP_TITLE = "AutoClicker / AutoTyper"


def _app_directory() -> str:
    """Folder containing the app (or the .exe when frozen by PyInstaller)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


SETTINGS_FILE = os.path.join(_app_directory(), "settings.json")

MODIFIERS = {"ctrl", "alt", "shift", "win"}
MODIFIER_ORDER = ("ctrl", "alt", "shift", "win")

DEFAULT_SETTINGS: dict[str, Any] = {
    "mode": "mouse",
    "mouse_button": "left",
    "key": "a",
    "text": "Hello world",
    "interval": "250",
    "unit": "ms",
    "hold": False,
    "hold_ms": "1000",
    "shift_hold": False,
    "hotkey": ["ctrl", "alt", "j"],
    "always_on_top": False,
}

# Canonical names for keys reported by pynput.
_KEY_ALIASES = {
    "control": "ctrl",
    "cmd": "win",
    "super": "win",
    "escape": "esc",
    "spacebar": "space",
    "del": "delete",
    "pgup": "page_up",
    "pgdn": "page_down",
}

# Names accepted in the "key to press" field.
_SPECIAL_KEYS: dict[str, Any] = {
    "space": keyboard.Key.space,
    "enter": keyboard.Key.enter,
    "return": keyboard.Key.enter,
    "tab": keyboard.Key.tab,
    "backspace": keyboard.Key.backspace,
    "esc": keyboard.Key.esc,
    "escape": keyboard.Key.esc,
    "delete": keyboard.Key.delete,
    "del": keyboard.Key.delete,
    "insert": keyboard.Key.insert,
    "home": keyboard.Key.home,
    "end": keyboard.Key.end,
    "page_up": keyboard.Key.page_up,
    "page_down": keyboard.Key.page_down,
    "up": keyboard.Key.up,
    "down": keyboard.Key.down,
    "left": keyboard.Key.left,
    "right": keyboard.Key.right,
    "caps_lock": keyboard.Key.caps_lock,
    "num_lock": keyboard.Key.num_lock,
    "scroll_lock": keyboard.Key.scroll_lock,
    "print_screen": keyboard.Key.print_screen,
    "pause": keyboard.Key.pause,
    "menu": keyboard.Key.menu,
    "shift": keyboard.Key.shift,
    "ctrl": keyboard.Key.ctrl,
    "control": keyboard.Key.ctrl,
    "alt": keyboard.Key.alt,
    "win": keyboard.Key.cmd,
    "cmd": keyboard.Key.cmd,
}
for _n in range(1, 13):
    _SPECIAL_KEYS[f"f{_n}"] = getattr(keyboard.Key, f"f{_n}")

KEY_CHOICES = (
    [chr(c) for c in range(ord("a"), ord("z") + 1)]
    + [str(d) for d in range(10)]
    + [
        "space",
        "enter",
        "tab",
        "backspace",
        "esc",
        "delete",
        "up",
        "down",
        "left",
        "right",
    ]
    + [f"f{n}" for n in range(1, 13)]
)


def key_identity(key: Any) -> str | None:
    """Return a stable string identity for a pynput key event."""
    if isinstance(key, keyboard.Key):
        name = (key.name or "").lower()
        return _KEY_ALIASES.get(name, name) or None
    if isinstance(key, keyboard.KeyCode):
        if key.char:
            return "space" if key.char == " " else key.char.lower()
        if key.vk is not None:
            return f"vk{key.vk}"
    return None


def canonical(name: str) -> str:
    """Collapse left/right modifier variants into one name."""
    if name.startswith(("ctrl_", "alt_", "shift_", "cmd_")):
        base = name.split("_", 1)[0]
        return "win" if base == "cmd" else base
    if name in ("win", "cmd_r"):
        return "win"
    return name


def make_combo(names: set[str] | frozenset[str]) -> tuple[str, ...]:
    canon = {canonical(n) for n in names}
    ordered = [m for m in MODIFIER_ORDER if m in canon]
    ordered.extend(sorted(canon - MODIFIERS))
    return tuple(ordered)


def display_key(name: str) -> str:
    if name.startswith("vk"):
        return name.upper()
    if len(name) == 1:
        return name.upper()
    pretty = {
        "ctrl": "Ctrl",
        "alt": "Alt",
        "shift": "Shift",
        "win": "Win",
        "esc": "Esc",
        "space": "Space",
        "page_up": "Page Up",
        "page_down": "Page Down",
        "caps_lock": "Caps Lock",
        "num_lock": "Num Lock",
        "scroll_lock": "Scroll Lock",
        "print_screen": "Print Screen",
    }
    return pretty.get(name, name.replace("_", " ").title())


def format_combo(combo: tuple[str, ...] | list[str]) -> str:
    return " + ".join(display_key(name) for name in combo) if combo else "None"


def parse_action_key(text: str) -> Any:
    """Turn the key field into something pynput can press."""
    value = text.strip().lower()
    if not value:
        raise ValueError("Enter a key to press.")
    if value in _SPECIAL_KEYS:
        return _SPECIAL_KEYS[value]
    if value.startswith("vk") and value[2:].isdigit():
        return keyboard.KeyCode.from_vk(int(value[2:]))
    if len(value) == 1:
        return keyboard.KeyCode.from_char(value)
    raise ValueError(f"Unknown key '{text}'. Use one character or a key name such as 'enter'.")


def load_settings() -> dict[str, Any]:
    settings = dict(DEFAULT_SETTINGS)
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as fh:
            loaded = json.load(fh)
        if isinstance(loaded, dict):
            settings.update({k: v for k, v in loaded.items() if k in DEFAULT_SETTINGS})
    except (OSError, ValueError):
        pass
    return settings


def run_actions(
    config: dict[str, Any],
    stop_event: threading.Event,
    messages: queue.Queue,
    note_injected: Callable[[], None],
    hold_probe: Callable[[], bool],
    run_id: int,
) -> None:
    """Worker thread: perform the configured action until asked to stop."""
    mode = config["mode"]
    controller = mouse.Controller() if mode == "mouse" else keyboard.Controller()
    button = (
        getattr(mouse.Button, config["mouse_button"], mouse.Button.left)
        if mode == "mouse"
        else None
    )
    key = config.get("key")
    text = config.get("text", "")
    text_index = 0

    hold_enabled = bool(config.get("hold", False))
    hold_seconds = float(config.get("hold_seconds", 0.0))
    shift_hold = bool(config.get("shift_hold", False))

    def should_hold() -> bool:
        return hold_enabled or (shift_hold and hold_probe())

    def press_key(key_to_press: Any) -> None:
        note_injected()
        hold = should_hold()
        controller.press(key_to_press)
        try:
            if hold:
                # wait() lets Stop interrupt the hold and still release the key.
                stop_event.wait(hold_seconds)
        finally:
            if hold:
                note_injected()
            controller.release(key_to_press)

    while not stop_event.is_set():
        try:
            if mode == "mouse":
                controller.click(button)
            elif mode == "key":
                press_key(key)
            elif mode == "text":
                char = text[text_index]
                if should_hold():
                    press_key(keyboard.KeyCode.from_char(char))
                else:
                    note_injected()
                    controller.type(char)
                text_index = (text_index + 1) % len(text)
        except Exception as exc:  # noqa: BLE001 - keep the GUI alive on input errors
            messages.put(("error", (run_id, f"Input error: {exc}")))
            break

        messages.put(("count", (run_id, 1)))
        if stop_event.wait(config["interval"]):
            break

    messages.put(("stopped", run_id))


class App:
    def __init__(self, root: tk.Tk, settings: dict[str, Any]) -> None:
        self.root = root
        self.settings = settings
        self.messages: queue.Queue = queue.Queue()
        self.stop_event: threading.Event | None = None
        self.worker: threading.Thread | None = None
        self.run_id = 0
        self.running = False
        self.count = 0

        self.hotkey: tuple[str, ...] = tuple(settings.get("hotkey") or DEFAULT_SETTINGS["hotkey"])
        self.capturing = False
        self.held: set[str] = set()
        self.lock = threading.Lock()
        self.suppress_until = 0.0

        self._build_ui()
        self._start_listener()

        self.root.after(80, self._poll_messages)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ------------------------------------------------------------------ UI

    def _build_ui(self) -> None:
        style = ttk.Style()
        style.configure("Title.TLabel", font=("Segoe UI", 16, "bold"))
        style.configure("Subtle.TLabel", font=("Segoe UI", 9), foreground="#666666")
        style.configure("Status.TLabel", font=("Segoe UI", 10, "bold"))

        self.root.title(APP_TITLE)
        self.root.geometry("500x610")
        self.root.minsize(460, 580)
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)

        main = ttk.Frame(self.root, padding=14)
        main.grid(row=0, column=0, sticky="nsew")
        main.columnconfigure(0, weight=1)

        self._build_header(main)

        # Action mode
        self._build_action_section(main)
        self._build_hold_section(main)
        self._build_timing_and_hotkey(main)
        self._build_controls(main)

        self._show_mode()

    def _build_header(self, parent: ttk.Frame) -> None:
        ttk.Label(parent, text=APP_TITLE, style="Title.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(
            parent,
            text="Repeat clicks, key presses or typed text at a fixed interval.",
            style="Subtle.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(2, 12))

    def _build_action_section(self, parent: ttk.Frame) -> None:
        mode_box = ttk.LabelFrame(parent, text="Action", padding=10)
        mode_box.grid(row=2, column=0, sticky="ew")
        self.mode_var = tk.StringVar(value=self.settings.get("mode", "mouse"))
        choices = (("mouse", "Mouse click"), ("key", "Key press"), ("text", "Type text"))
        for index, (value, label) in enumerate(choices):
            ttk.Radiobutton(
                mode_box,
                text=label,
                value=value,
                variable=self.mode_var,
                command=self._show_mode,
            ).grid(row=0, column=index, sticky="w", padx=(0, 18))

        # Mode-specific settings all share one grid cell.
        area = ttk.Frame(parent)
        area.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        area.columnconfigure(0, weight=1)

        self.mouse_frame = ttk.Frame(area)
        self.key_frame = ttk.Frame(area)
        self.text_frame = ttk.Frame(area)
        for frame in (self.mouse_frame, self.key_frame, self.text_frame):
            frame.grid(row=0, column=0, sticky="ew")

        ttk.Label(self.mouse_frame, text="Mouse button:").grid(row=0, column=0, sticky="w")
        self.mouse_var = tk.StringVar(value=self.settings.get("mouse_button", "left").capitalize())
        ttk.Combobox(
            self.mouse_frame,
            textvariable=self.mouse_var,
            values=["Left", "Right", "Middle"],
            state="readonly",
            width=14,
        ).grid(row=0, column=1, sticky="w", padx=(10, 0))

        ttk.Label(self.key_frame, text="Key to press:").grid(row=0, column=0, sticky="w")
        self.key_var = tk.StringVar(value=self.settings.get("key", "a"))
        ttk.Combobox(
            self.key_frame, textvariable=self.key_var, values=KEY_CHOICES, width=22
        ).grid(row=0, column=1, sticky="w", padx=(10, 0))
        self._hint(
            self.key_frame, "One character or a key name (enter, space, f5, ...).", 1, 1
        )

        ttk.Label(self.text_frame, text="Text to type:").grid(row=0, column=0, sticky="nw")
        self.text_var = tk.StringVar(value=self.settings.get("text", "Hello world"))
        ttk.Entry(self.text_frame, textvariable=self.text_var, width=42).grid(
            row=0, column=1, sticky="ew", padx=(10, 0)
        )
        self.text_frame.columnconfigure(1, weight=1)
        self._hint(
            self.text_frame,
            "Types one character per interval, then repeats from the start.",
            1,
            1,
        )

    @staticmethod
    def _hint(parent: ttk.Frame, text: str, row: int, column: int) -> None:
        ttk.Label(parent, text=text, style="Subtle.TLabel").grid(
            row=row, column=column, sticky="w", padx=(10, 0), pady=(3, 0)
        )

    def _build_hold_section(self, parent: ttk.Frame) -> None:
        hold_box = ttk.LabelFrame(parent, text="Key hold", padding=10)
        hold_box.grid(row=4, column=0, sticky="ew", pady=(8, 0))
        self.hold_var = tk.BooleanVar(value=bool(self.settings.get("hold", False)))
        self.shift_hold_var = tk.BooleanVar(value=bool(self.settings.get("shift_hold", False)))
        self.hold_ms_var = tk.StringVar(value=str(self.settings.get("hold_ms", "1000")))
        self.hold_check = ttk.Checkbutton(
            hold_box, text="Hold key instead of tapping", variable=self.hold_var
        )
        self.hold_check.grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(hold_box, text="Hold for (ms):").grid(row=1, column=0, sticky="w", pady=(5, 0))
        self.hold_entry = ttk.Entry(hold_box, textvariable=self.hold_ms_var, width=10)
        self.hold_entry.grid(row=1, column=1, sticky="w", padx=(10, 0), pady=(5, 0))
        self.shift_hold_check = ttk.Checkbutton(
            hold_box,
            text="Hold only while Shift is physically held",
            variable=self.shift_hold_var,
        )
        self.shift_hold_check.grid(row=2, column=0, columnspan=2, sticky="w", pady=(5, 0))
        ttk.Label(
            hold_box,
            text="With Shift held, the letter is pressed down and released after the hold time.",
            style="Subtle.TLabel",
        ).grid(row=3, column=0, columnspan=2, sticky="w", pady=(4, 0))
        self.hold_widgets = (
            self.hold_check,
            self.hold_entry,
            self.shift_hold_check,
        )

    def _build_timing_and_hotkey(self, parent: ttk.Frame) -> None:
        timing = ttk.LabelFrame(parent, text="Timing", padding=10)
        timing.grid(row=5, column=0, sticky="ew", pady=(12, 0))
        ttk.Label(timing, text="Interval:").grid(row=0, column=0, sticky="w")
        self.interval_var = tk.StringVar(value=str(self.settings.get("interval", "250")))
        ttk.Entry(timing, textvariable=self.interval_var, width=10).grid(
            row=0, column=1, sticky="w", padx=(10, 0)
        )
        self.unit_var = tk.StringVar(value=self.settings.get("unit", "ms"))
        ttk.Combobox(
            timing,
            textvariable=self.unit_var,
            values=["ms", "sec"],
            state="readonly",
            width=8,
        ).grid(row=0, column=2, sticky="w", padx=(6, 0))

        hotkey_box = ttk.LabelFrame(parent, text="Start / Stop hotkey", padding=10)
        hotkey_box.grid(row=6, column=0, sticky="ew", pady=(12, 0))
        self.hotkey_label = ttk.Label(
            hotkey_box, text=format_combo(self.hotkey), font=("Segoe UI", 11, "bold")
        )
        self.hotkey_label.grid(row=0, column=0, sticky="w")
        self.hotkey_button = ttk.Button(
            hotkey_box, text="Change...", command=self._begin_capture, width=14
        )
        self.hotkey_button.grid(row=0, column=1, sticky="e")
        hotkey_box.columnconfigure(0, weight=1)
        ttk.Label(
            hotkey_box,
            text="Works even when the window isn't focused. Hold modifiers while pressing the key.",
            style="Subtle.TLabel",
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(5, 0))

    def _build_controls(self, parent: ttk.Frame) -> None:
        controls = ttk.Frame(parent)
        controls.grid(row=7, column=0, sticky="ew", pady=(14, 0))
        self.toggle_button = ttk.Button(
            controls, text="Start", command=self._toggle_requested, width=14
        )
        self.toggle_button.grid(row=0, column=0, sticky="w")
        ttk.Button(controls, text="Reset count", command=self._reset_count, width=14).grid(
            row=0, column=1, sticky="w", padx=(8, 0)
        )
        self.status_label = ttk.Label(controls, text="Stopped", style="Status.TLabel")
        self.status_label.grid(row=0, column=2, sticky="e")
        self.count_label = ttk.Label(controls, text="0 actions")
        self.count_label.grid(row=1, column=2, sticky="e")
        controls.columnconfigure(2, weight=1)

        self.top_var = tk.BooleanVar(value=bool(self.settings.get("always_on_top", False)))
        ttk.Checkbutton(
            parent,
            text="Always on top",
            variable=self.top_var,
            command=self._toggle_topmost,
        ).grid(row=8, column=0, sticky="w", pady=(10, 0))
        self._toggle_topmost()

    def _toggle_topmost(self) -> None:
        self.root.attributes("-topmost", self.top_var.get())

    def _show_mode(self) -> None:
        mode = self.mode_var.get()
        frames = {"mouse": self.mouse_frame, "key": self.key_frame, "text": self.text_frame}
        for frame in frames.values():
            frame.grid_remove()
        frames[mode].grid()

        state = "normal" if mode in ("key", "text") else "disabled"
        for widget in self.hold_widgets:
            widget.configure(state=state)

    # -------------------------------------------------------------- listener

    def _start_listener(self) -> None:
        self.listener = keyboard.Listener(
            on_press=self._on_key_press, on_release=self._on_key_release
        )
        self.listener.start()
        if not self.listener.is_alive():
            self._error("Could not start the global keyboard listener.")

    def _on_key_press(self, key: Any) -> None:
        identity = key_identity(key)
        if identity is None:
            return
        with self.lock:
            capturing = self.capturing
            previous = set(self.held)
            self.held.add(identity)
            injected = time.monotonic() < self.suppress_until

        if capturing:
            if identity == "esc":
                self.messages.put(("capture_cancelled", None))
            elif canonical(identity) not in MODIFIERS:
                self.messages.put(("hotkey", make_combo(previous | {identity})))
            return

        if canonical(identity) in MODIFIERS or identity in previous or injected:
            return
        if make_combo(previous | {identity}) == self.hotkey:
            self.messages.put(("toggle_request", None))

    def _on_key_release(self, key: Any) -> None:
        identity = key_identity(key)
        if identity is None:
            return
        with self.lock:
            self.held.discard(identity)

    def shift_held(self) -> bool:
        """True while any physical Shift key is down."""
        with self.lock:
            return any(canonical(name) == "shift" for name in self.held)

    def _note_injected(self) -> None:
        """Ignore simulated keys for a moment so they can't trigger the hotkey."""
        with self.lock:
            self.suppress_until = time.monotonic() + 0.08

    # ------------------------------------------------------------- actions

    def _error(self, message: str) -> None:
        messagebox.showerror(APP_TITLE, message, parent=self.root)

    @staticmethod
    def _to_number(raw: str) -> float | None:
        try:
            return float(raw.strip().replace(",", "."))
        except ValueError:
            return None

    def _config(self) -> dict[str, Any] | None:
        """Validate the form and return a snapshot for the worker thread."""
        amount = self._to_number(self.interval_var.get())
        if amount is None:
            self._error("Interval must be a number.")
            return None
        if not 0 < amount < 86_400:
            self._error("Interval must be greater than 0 and less than a day.")
            return None

        mode = self.mode_var.get()
        config: dict[str, Any] = {
            "mode": mode,
            "interval": amount / 1000 if self.unit_var.get() == "ms" else amount,
        }
        if mode == "mouse":
            config["mouse_button"] = self.mouse_var.get().lower()
        elif mode == "key":
            try:
                config["key"] = parse_action_key(self.key_var.get())
            except ValueError as exc:
                self._error(str(exc))
                return None
        else:
            text = self.text_var.get()
            if not text:
                self._error("Enter some text to type.")
                return None
            config["text"] = text

        if mode in ("key", "text"):
            hold = bool(self.hold_var.get())
            shift_hold = bool(self.shift_hold_var.get())
            config["hold"] = hold
            config["shift_hold"] = shift_hold
            config["hold_seconds"] = 0.0
            if hold or shift_hold:
                hold_ms = self._to_number(self.hold_ms_var.get())
                if hold_ms is None:
                    self._error("Hold duration must be a number of milliseconds.")
                    return None
                if not 0 < hold_ms < 86_400_000:
                    self._error("Hold duration must be greater than 0.")
                    return None
                config["hold_seconds"] = hold_ms / 1000
        return config

    def _toggle_requested(self) -> None:
        if self.running:
            self._stop()
        else:
            self._start()

    def _start(self) -> None:
        config = self._config()
        if config is None:
            return
        self.stop_event = threading.Event()
        self.run_id += 1
        self.running = True
        self.count = 0
        self._show_running_state()
        self.worker = threading.Thread(
            target=run_actions,
            args=(
                config,
                self.stop_event,
                self.messages,
                self._note_injected,
                self.shift_held,
                self.run_id,
            ),
            daemon=True,
        )
        self.worker.start()
        self._save_settings()

    def _stop(self) -> None:
        if self.stop_event is not None:
            self.stop_event.set()
        self.running = False
        self._show_running_state()

    def _show_running_state(self) -> None:
        self.toggle_button.configure(text="Stop" if self.running else "Start")
        self.status_label.configure(
            text="Running" if self.running else "Stopped",
            foreground="#0a7f2a" if self.running else "#666666",
        )

    def _reset_count(self) -> None:
        self.count = 0
        self.count_label.configure(text="0 actions")

    # ------------------------------------------------------------- hotkey

    def _begin_capture(self) -> None:
        with self.lock:
            if self.capturing:
                self.capturing = False
                self._restore_hotkey_label()
                return
            self.capturing = True
        self.hotkey_label.configure(text="Press a combination...")
        self.hotkey_button.configure(text="Cancel")

    def _restore_hotkey_label(self) -> None:
        self.hotkey_label.configure(text=format_combo(self.hotkey))
        self.hotkey_button.configure(text="Change...")

    def _set_hotkey(self, combo: tuple[str, ...]) -> None:
        self.hotkey = combo
        with self.lock:
            self.capturing = False
        self._restore_hotkey_label()
        self._save_settings()

    # ----------------------------------------------------------- messages

    def _poll_messages(self) -> None:
        while True:
            try:
                kind, payload = self.messages.get_nowait()
            except queue.Empty:
                break
            if kind == "toggle_request":
                self._toggle_requested()
            elif kind == "hotkey":
                self._set_hotkey(tuple(payload))
            elif kind == "capture_cancelled":
                with self.lock:
                    self.capturing = False
                self._restore_hotkey_label()
            elif kind == "stopped":
                if payload != self.run_id:
                    continue
                if self.running:
                    self._stop()
            elif kind in ("count", "error"):
                message_run_id, data = payload
                if message_run_id != self.run_id:
                    continue
                if kind == "count":
                    self.count += data
                    self.count_label.configure(text=f"{self.count} actions")
                else:
                    self._error(str(data))
                    self._stop()
        self.root.after(80, self._poll_messages)

    # ----------------------------------------------------------- settings

    def current_settings(self) -> dict[str, Any]:
        return {
            "mode": self.mode_var.get(),
            "mouse_button": self.mouse_var.get().lower(),
            "key": self.key_var.get(),
            "text": self.text_var.get(),
            "interval": self.interval_var.get(),
            "unit": self.unit_var.get(),
            "hold": bool(self.hold_var.get()),
            "hold_ms": self.hold_ms_var.get(),
            "shift_hold": bool(self.shift_hold_var.get()),
            "hotkey": list(self.hotkey),
            "always_on_top": bool(self.top_var.get()),
        }

    def _save_settings(self) -> None:
        try:
            with open(SETTINGS_FILE, "w", encoding="utf-8") as fh:
                json.dump(self.current_settings(), fh, indent=2)
        except OSError:
            pass

    def _on_close(self) -> None:
        self._stop()
        self._save_settings()
        try:
            self.listener.stop()
        except Exception:  # noqa: BLE001
            pass
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    App(root, load_settings())
    root.mainloop()


if __name__ == "__main__":
    main()
