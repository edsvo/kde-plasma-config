# kde-plasma-config

A personal KDE Plasma configuration script that configures Virtual Desktop
keyboard shortcuts.

## Features

- Removes `Meta+1` through `Meta+9` from the Task Manager entry shortcuts in
  KDE Plasma, preserving any other shortcuts assigned to those entries.
- Binds `Meta+1` through `Meta+8` exclusively to the `Switch to Desktop 1`
  through `Switch to Desktop 8` actions, removing other shortcuts from those
  actions, such as `Meta+F1` and `Ctrl+F1`.
- Clears shortcuts from the `Switch to Desktop 9` through
  `Switch to Desktop 25` actions.
- Binds `Meta+Shift+1` through `Meta+Shift+8` to the `Window to Desktop 1`
  through `Window to Desktop 8` actions.
- Clears shortcuts from other KWin global shortcut actions that change Virtual
  Desktops:
  - `Switch One Desktop Down`, `Switch One Desktop Up`,
    `Switch One Desktop to the Left`, `Switch One Desktop to the Right`
  - `Switch to Next Desktop` and `Switch to Previous Desktop`
  - `Window One Desktop Down`, `Window One Desktop Up`,
    `Window One Desktop to the Left`, `Window One Desktop to the Right`
- Resets all affected shortcuts to the KGlobalAccel defaults.
- The script is idempotent. Running it repeatedly produces the same result.

## Requirements

- KDE Plasma 6 (tested on version 6.6.7 with Wayland)
- Python 3.9 or later
- `busctl` (part of systemd, normally installed on KDE Plasma systems)
- A US keyboard layout for the `Meta+Shift+1` through `Meta+Shift+8` bindings

For `Meta+Shift+1` through `Meta+Shift+8`, the script registers the shifted
keysym instead of the plain digit because KWin strips the consumed Shift
modifier and matches the resulting symbol. For example, the
`kglobalshortcutsrc` file shows `Meta+@` for `Meta+Shift+2`. This mapping
assumes a US keyboard layout. On other layouts, the shifted symbols differ.

## Usage

Run the script with one of the following options:

```bash
# preview changes without applying them
./kde-plasma-config.py --dry-run

# apply the shortcut configuration
./kde-plasma-config.py

# restore all affected shortcuts to the KGlobalAccel defaults
./kde-plasma-config.py --reset

# preview the reset
./kde-plasma-config.py --reset --dry-run
```

The script uses the KGlobalAccel D-Bus `setForeignShortcutKeys` API, which KDE
System Settings also uses. Changes take effect immediately, and KGlobalAccel
persists them to the `~/.config/kglobalshortcutsrc` file. You don't need to
sign out or restart KWin. If the script writes changes, it waits up to
3&nbsp;seconds for KGlobalAccel to flush the file and prints a warning if the
file is not flushed in that time.

## Notes

- The script removes `Meta+1` through `Meta+9` from the Task Manager entries so
  that those shortcuts can switch Virtual Desktops.
- `--reset` restores the KGlobalAccel default shortcuts for every action that
  the script can modify, including Task Manager entries, numbered Virtual
  Desktop actions, and other Virtual Desktop navigation actions. It restores
  defaults, not a custom configuration.
- Backing up the `~/.config/kglobalshortcutsrc` file before the first run is
  optional. The script changes live shortcuts through KGlobalAccel, and
  `--reset` restores KGlobalAccel defaults rather than previous custom
  bindings, so a backup preserves those bindings if you want to restore them.

## Development

The unit tests use only the Python standard library. Run them from the
repository root:

```bash
python3 -m unittest discover -s tests -v
```

## License

Licensed under the MIT license. See the [`LICENSE`](LICENSE) file.
