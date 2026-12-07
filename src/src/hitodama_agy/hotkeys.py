"""Global Windows hotkeys for Circle to Ask, Hold-to-Dictate, and Voice Command."""

from __future__ import annotations

from collections.abc import Callable

from pynput import keyboard


class GlobalHotkeyManager:
    """Registers non-conflicting global hotkeys using pynput."""

    def __init__(
        self,
        on_circle: Callable[[], None],
        on_dictate_toggle: Callable[[], None],
        on_command: Callable[[], None],
    ) -> None:
        self._on_circle = on_circle
        self._on_dictate_toggle = on_dictate_toggle
        self._on_command = on_command
        self._listener: keyboard.GlobalHotKeys | None = None

    def start(self) -> None:
        """Start listening for global hotkeys in a background thread."""
        if self._listener is not None:
            return
        self._listener = keyboard.GlobalHotKeys(
            {
                "<ctrl>+<shift>+<space>": self._on_circle,
                "<ctrl>+<alt>+<space>": self._on_dictate_toggle,
                "<alt>+<shift>+<space>": self._on_command,
            }
        )
        self._listener.start()

    def stop(self) -> None:
        """Stop the global hotkey listener."""
        if self._listener is not None:
            self._listener.stop()
            self._listener = None
