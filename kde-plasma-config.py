#!/usr/bin/env python3
# Copyright (c) 2026 Ed Svoboda
# SPDX-License-Identifier: MIT

"""Configures KDE Plasma settings.

Configures Virtual Desktop keyboard shortcuts:

- Removes Meta+1 through Meta+9 from the Task Manager entry shortcuts in
  KDE Plasma.
- Binds Meta+1 through Meta+8 to the Switch to Desktop 1 through 8 actions,
  removes other shortcuts from those actions, and clears shortcuts from the
  Switch to Desktop 9 through 25 actions.
- Clears shortcuts from other KWin global shortcut actions that change Virtual
  Desktops: the Switch One Desktop and Window One Desktop actions, Switch to
  Next Desktop, and Switch to Previous Desktop.
- Binds Meta+Shift+1 through Meta+Shift+8 to the Window to Desktop 1 through 8
  actions. It registers the shifted keysym for a US keyboard layout because
  that is what KWin matches for Shift+digit global shortcuts.

Calls the KGlobalAccel D-Bus API in KDE Plasma 6 by using the `busctl` command.
Changes take effect immediately, and KGlobalAccel writes them to the
`~/.config/kglobalshortcutsrc` file. `--reset` restores the KGlobalAccel
defaults for every action the script can modify.

Usage:
    ./kde-plasma-config.py --dry-run         # show what would change
    ./kde-plasma-config.py                   # apply changes
    ./kde-plasma-config.py --reset           # restore defaults
    ./kde-plasma-config.py --reset --dry-run # preview restoring defaults
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

DESKTOP_COUNT = 8
MAX_DESKTOPS = 25
TASK_MANAGER_SLOTS = 9

# Other KWin global shortcut actions that switch the current Virtual Desktop
# or move a window to an adjacent Virtual Desktop. In KWin, moving a window to
# an adjacent desktop also switches the view to that desktop. The script clears
# their shortcuts so that the configured Meta+N and Meta+Shift+N bindings are
# the only shortcuts for changing Virtual Desktops.
DESKTOP_NAVIGATION_ACTIONS = (
    "Switch One Desktop Down",
    "Switch One Desktop Up",
    "Switch One Desktop to the Left",
    "Switch One Desktop to the Right",
    "Switch to Next Desktop",
    "Switch to Previous Desktop",
    "Window One Desktop Down",
    "Window One Desktop Up",
    "Window One Desktop to the Left",
    "Window One Desktop to the Right",
)

DEST = "org.kde.kglobalaccel"
OBJECT_PATH = "/kglobalaccel"
INTERFACE = "org.kde.KGlobalAccel"

# Qt 6 QKeySequence combined key codes use this layout: (modifiers << 24) | key.
META = 0x10000000
SHIFT = 0x02000000
CTRL = 0x04000000
ALT = 0x08000000
# Strips modifier bits while keeping the special-key flag (0x01000000) and
# the lower 24 bits of the key code.
KEY_MASK = 0x01FFFFFF
MODIFIER_NAMES = (
    (META, "Meta"),
    (CTRL, "Ctrl"),
    (ALT, "Alt"),
    (SHIFT, "Shift"),
)

# KWin strips the consumed Shift modifier from global shortcuts and matches
# the shifted keysym. On a US keyboard layout, each Meta+Shift+digit shortcut
# therefore matches only when it is stored with its shifted symbol, such as
# Meta+! for Meta+Shift+1.
SHIFTED_DIGITS = {
    1: "!",
    2: "@",
    3: "#",
    4: "$",
    5: "%",
    6: "^",
    7: "&",
    8: "*",
}
SHIFTED_SYMBOL_TO_DIGIT = {
    ord(symbol): digit for digit, symbol in SHIFTED_DIGITS.items()
}

# Qt key codes for common non-printable keys, used when formatting shortcuts.
SPECIAL_KEY_NAMES = {
    0x01000000: "Esc",
    0x01000001: "Tab",
    0x01000002: "Backtab",
    0x01000003: "Backspace",
    0x01000004: "Return",
    0x01000005: "Enter",
    0x01000006: "Insert",
    0x01000007: "Delete",
    0x01000010: "Home",
    0x01000011: "End",
    0x01000012: "Left",
    0x01000013: "Up",
    0x01000014: "Right",
    0x01000015: "Down",
    0x01000016: "PageUp",
    0x01000017: "PageDown",
}

# A shortcut is a tuple of one or more chord key codes.
Shortcut = tuple[int, ...]


def key_meta(n: int) -> int:
    return META | ord(str(n))


def key_meta_shifted_symbol(n: int) -> int:
    return META | ord(SHIFTED_DIGITS[n])


def key_legacy_shift_meta(n: int) -> int:
    # KWin does not match Meta+Shift+N stored directly for digit keys. This
    # encoding identifies entries written in that form so the script can remove
    # them.
    return META | SHIFT | ord(str(n))


def key_name(key: int) -> str:
    """Returns a human-readable name for a Qt key code without modifiers."""
    if key in SPECIAL_KEY_NAMES:
        return SPECIAL_KEY_NAMES[key]
    if 0x01000030 <= key <= 0x01000052:
        return f"F{key - 0x01000030 + 1}"
    if key == 0x20:
        return "Space"
    if 0x21 <= key <= 0x7E:
        char = chr(key)
        return char.upper() if char.isalpha() else char
    return f"Key_0x{key:x}"


def format_key_code(code: int) -> str:
    """Formats a combined Qt key code and normalizes shifted symbols to digits."""
    modifiers = [name for bit, name in MODIFIER_NAMES if code & bit]
    key = code & KEY_MASK
    if key == 0:
        return "none"

    shifted_digit = SHIFTED_SYMBOL_TO_DIGIT.get(key)
    if shifted_digit is not None:
        name = str(shifted_digit)
        if "Shift" not in modifiers:
            modifiers.append("Shift")
    else:
        name = key_name(key)
    return "+".join((*modifiers, name))


def format_shortcut(shortcut: Shortcut) -> str:
    if not shortcut:
        return "none"
    return " ".join(format_key_code(code) for code in shortcut)


def format_shortcuts(shortcuts: list[Shortcut]) -> str:
    if not shortcuts:
        return "none"
    return ", ".join(format_shortcut(shortcut) for shortcut in shortcuts)


def action_id_args(component: str, action: str) -> list[str]:
    # A KGlobalAccel action ID is
    # [component, action, friendlyComponent, friendlyAction].
    # busctl expects the array length followed by its elements.
    return ["4", component, action, "", ""]


def busctl_call(method: str, *args: str, json_output: bool = False) -> str:
    cmd = ["busctl"]
    if json_output:
        cmd.append("--json=short")
    cmd.extend(
        ["--user", "call", DEST, OBJECT_PATH, INTERFACE, method, *args]
    )
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    except FileNotFoundError as exc:
        raise RuntimeError(
            "busctl not found (it is normally part of systemd)"
        ) from exc
    if result.returncode != 0:
        message = result.stderr.strip() or f"busctl call {method} failed"
        raise RuntimeError(message)
    return result.stdout.strip()


def parse_keys(output: str) -> list[Shortcut]:
    try:
        payload = json.loads(output)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"invalid JSON from busctl: {exc}") from exc

    out_args = payload.get("data")
    if not isinstance(out_args, list) or not out_args:
        return []

    shortcuts: list[Shortcut] = []
    for element in out_args[0]:
        try:
            chords = tuple(int(code) for code in element[0])
        except (IndexError, TypeError, ValueError) as exc:
            raise RuntimeError(f"unexpected shortcut reply: {output}") from exc
        # KGlobalAccel returns an unbound action as a single zero key sequence,
        # which the script must not treat as a real shortcut.
        shortcut = tuple(code for code in chords if code != 0)
        if shortcut:
            shortcuts.append(shortcut)
    return shortcuts


def get_keys(component: str, action: str) -> list[Shortcut]:
    output = busctl_call(
        "shortcutKeys",
        "as",
        *action_id_args(component, action),
        json_output=True,
    )
    return parse_keys(output)


def get_default_keys(component: str, action: str) -> list[Shortcut]:
    output = busctl_call(
        "defaultShortcutKeys",
        "as",
        *action_id_args(component, action),
        json_output=True,
    )
    return parse_keys(output)


def set_keys(component: str, action: str, shortcuts: list[Shortcut]) -> None:
    # The D-Bus signature is actionId (as), followed by shortcuts (a(ai)).
    # busctl encodes each array with its length first; each shortcut struct
    # holds one array of four chord slots (unused slots are zero).
    args = ["asa(ai)", *action_id_args(component, action), str(len(shortcuts))]
    for shortcut in shortcuts:
        chords = list(shortcut)[:4]
        chords.extend([0] * (4 - len(chords)))
        args.append("4")
        args.extend(str(code) for code in chords)
    busctl_call("setForeignShortcutKeys", *args)


def shortcut_labels(component: str, action: str) -> str:
    return f"{component}: {action}"


def apply_change(
    dry_run: bool,
    component: str,
    action: str,
    shortcuts: list[Shortcut],
    description: str,
) -> bool:
    """Previews or applies a shortcut update and verifies the read-back.

    Returns True if the change is written, or False in dry-run mode.
    """
    label = shortcut_labels(component, action)
    verb = "would " if dry_run else ""
    display = format_shortcuts(shortcuts)
    if dry_run:
        print(f"{verb}{description}: {label} -> {display}")
        return False

    set_keys(component, action, shortcuts)
    actual = get_keys(component, action)
    if sorted(actual) != sorted(shortcuts):
        raise RuntimeError(
            f"failed to set {label}: expected {display}, "
            f"got {format_shortcuts(actual)}"
        )
    print(f"{description}: {label} -> {display}")
    return True


def free_task_manager_shortcuts(dry_run: bool) -> bool:
    """Removes the Meta+slot shortcut from each Task Manager entry.

    Other shortcuts assigned to the entry are preserved.
    """
    changed = False
    for slot in range(1, TASK_MANAGER_SLOTS + 1):
        action = f"activate task manager entry {slot}"
        current = get_keys("plasmashell", action)
        wanted_removed = (key_meta(slot),)
        if wanted_removed not in current:
            print(f"already free: plasmashell: {action}")
            continue
        target = [shortcut for shortcut in current if shortcut != wanted_removed]
        changed = (
            apply_change(
                dry_run,
                "plasmashell",
                action,
                target,
                f"clear Meta+{slot} from Task Manager entry {slot}",
            )
            or changed
        )
    return changed


def bind_desktop_shortcuts(dry_run: bool) -> bool:
    """Configures Virtual Desktop switching and window-send shortcuts.

    - The script binds each Switch to Desktop N action for desktops 1 through
      DESKTOP_COUNT exclusively to Meta+N.
    - It clears Switch to Desktop actions above DESKTOP_COUNT.
    - It binds Window to Desktop N to Meta+Shift+N (stored as the shifted
      keysym), replacing any entry that stores Meta+Shift+N directly.
    - It clears other Virtual Desktop navigation actions.
    """
    changed = False
    for desktop in range(1, MAX_DESKTOPS + 1):
        switch_action = f"Switch to Desktop {desktop}"
        current = get_keys("kwin", switch_action)
        if desktop <= DESKTOP_COUNT:
            target = [(key_meta(desktop),)]
            description = (
                f"bind Meta+{desktop} to switch to desktop {desktop} "
                "(remove other shortcuts)"
            )
        else:
            target = []
            description = f"clear shortcuts from {switch_action}"
        if sorted(current) == sorted(target):
            if desktop <= DESKTOP_COUNT:
                print(
                    f"already bound: kwin: {switch_action} (Meta+{desktop})"
                )
            continue
        changed = (
            apply_change(dry_run, "kwin", switch_action, target, description)
            or changed
        )

    for desktop in range(1, DESKTOP_COUNT + 1):
        move_action = f"Window to Desktop {desktop}"
        current_raw = get_keys("kwin", move_action)
        legacy = (key_legacy_shift_meta(desktop),)
        current = [shortcut for shortcut in current_raw if shortcut != legacy]
        code = (key_meta_shifted_symbol(desktop),)
        if code not in current:
            current.append(code)
        if current == current_raw:
            print(
                f"already bound: kwin: {move_action} (Meta+Shift+{desktop})"
            )
        else:
            changed = (
                apply_change(
                    dry_run,
                    "kwin",
                    move_action,
                    current,
                    f"bind Meta+Shift+{desktop} to send window to desktop {desktop}",
                )
                or changed
            )

    for action in DESKTOP_NAVIGATION_ACTIONS:
        current = get_keys("kwin", action)
        if not current:
            continue
        changed = (
            apply_change(
                dry_run,
                "kwin",
                action,
                [],
                f"clear Virtual Desktop shortcut {action}",
            )
            or changed
        )
    return changed


def affected_actions() -> Iterator[tuple[str, str]]:
    """Yields every shortcut action the script can modify.

    KWin actions come first, so resetting them releases Meta+1 through Meta+8
    before the script resets the Task Manager entries to defaults that use
    those shortcuts again.
    """
    for desktop in range(1, MAX_DESKTOPS + 1):
        yield "kwin", f"Switch to Desktop {desktop}"
    for desktop in range(1, DESKTOP_COUNT + 1):
        yield "kwin", f"Window to Desktop {desktop}"
    for action in DESKTOP_NAVIGATION_ACTIONS:
        yield "kwin", action
    for slot in range(1, TASK_MANAGER_SLOTS + 1):
        yield "plasmashell", f"activate task manager entry {slot}"


def reset_shortcuts(dry_run: bool) -> bool:
    """Restores every modifiable shortcut action to the KGlobalAccel defaults."""
    changed = False
    for component, action in affected_actions():
        current = get_keys(component, action)
        defaults = get_default_keys(component, action)
        label = shortcut_labels(component, action)
        if sorted(current) == sorted(defaults):
            print(f"already default: {label}")
            continue
        changed = (
            apply_change(
                dry_run,
                component,
                action,
                defaults,
                f"reset defaults for {label}",
            )
            or changed
        )
    return changed


def validate_configuration() -> None:
    """Validates desktop counts and the US keyboard-layout shifted-digit mapping."""
    if not 1 <= TASK_MANAGER_SLOTS <= 9:
        raise RuntimeError("TASK_MANAGER_SLOTS must be between 1 and 9")
    if not 1 <= DESKTOP_COUNT <= 9:
        raise RuntimeError("DESKTOP_COUNT must be between 1 and 9")
    if DESKTOP_COUNT > MAX_DESKTOPS:
        raise RuntimeError(
            "DESKTOP_COUNT must not exceed MAX_DESKTOPS"
        )
    if TASK_MANAGER_SLOTS < DESKTOP_COUNT:
        raise RuntimeError(
            "TASK_MANAGER_SLOTS must be at least DESKTOP_COUNT"
        )
    missing = [
        desktop
        for desktop in range(1, DESKTOP_COUNT + 1)
        if desktop not in SHIFTED_DIGITS
    ]
    if missing:
        raise RuntimeError(
            "SHIFTED_DIGITS is missing entries for desktops: "
            + ", ".join(str(desktop) for desktop in missing)
        )
    invalid_symbols = [
        f"{desktop}={symbol!r}"
        for desktop, symbol in SHIFTED_DIGITS.items()
        if not isinstance(symbol, str) or len(symbol) != 1
    ]
    if invalid_symbols:
        raise RuntimeError(
            "SHIFTED_DIGITS values must be single characters: "
            + ", ".join(invalid_symbols)
        )


def config_path() -> Path:
    xdg_config_home = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg_config_home) if xdg_config_home else Path.home() / ".config"
    return base / "kglobalshortcutsrc"


def read_config() -> bytes | None:
    try:
        return config_path().read_bytes()
    except OSError:
        return None


def wait_for_config_flush(previous: bytes | None, timeout: float = 3.0) -> None:
    """Waits for KGlobalAccel to write its configuration file asynchronously."""
    deadline = time.monotonic() + timeout
    path = config_path()
    last = previous
    changed = False
    while time.monotonic() < deadline:
        try:
            current = path.read_bytes()
        except OSError:
            current = None
        if current != previous:
            changed = True
            if current == last:
                return
            last = current
        time.sleep(0.05)
    if not changed:
        print(
            "warning: shortcut changes were applied via D-Bus, but "
            f"{path} was not flushed within {timeout:.1f}s; KGlobalAccel "
            "will finish persisting it asynchronously.",
            file=sys.stderr,
        )


def check_plasma_version() -> None:
    """Raises RuntimeError if the detected KDE Plasma version is older than 6.

    Returns without error if plasmashell is unavailable or its version cannot
    be parsed.
    """

    try:
        result = subprocess.run(
            ["plasmashell", "--version"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return
    if result.returncode != 0:
        return
    for token in result.stdout.split():
        parts = token.split(".")
        if parts[0].isdigit():
            if int(parts[0]) < 6:
                raise RuntimeError(
                    "KDE Plasma 6 or newer is required "
                    f"(found {result.stdout.strip()})"
                )

            return


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Configure KDE Plasma settings."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="show changes without applying them",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="restore all affected shortcuts to their defaults",
    )
    args = parser.parse_args()

    try:
        validate_configuration()
        check_plasma_version()
        config_before = read_config()
        if args.reset:
            changed = reset_shortcuts(args.dry_run)
        else:
            changed = free_task_manager_shortcuts(args.dry_run)
            changed = bind_desktop_shortcuts(args.dry_run) or changed
        if changed and not args.dry_run:
            wait_for_config_flush(config_before)
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
