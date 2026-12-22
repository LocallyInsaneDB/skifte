<div align="center">

# Skifte

**Switch between apps that share a screen, see what's new, and get your windows back after a restart.**

[![Windows](https://img.shields.io/badge/Windows-11-0078D4)](#requirements)
[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](#requirements)
[![Qt](https://img.shields.io/badge/UI-PySide6-41CD52?logo=qt&logoColor=white)](#requirements)
[![License](https://img.shields.io/badge/license-MIT-566059)](LICENSE)

<img src="docs/images/groups.png" alt="Two groups of apps, each with its own hotkey, screen and arrangement" width="820">

</div>

---

## Contents

- [Why this exists](#why-this-exists)
- [Quick start](#quick-start)
- [Set up your first group](#set-up-your-first-group)
- [The island](#the-island)
- [Startup layouts](#startup-layouts)
- [Mouse gesture](#mouse-gesture)
- [Command line](#command-line)
- [What it reads and stores](#what-it-reads-and-stores)
- [Tests](#tests)
- [Repository layout](#repository-layout)
- [Known limitations](#known-limitations)
- [Requirements](#requirements)

---

## Why this exists

Teams and Outlook both want a whole screen, and there is often one screen to spare. Skifte (Swedish for *shift* or
*change*) lets them share it.

| Need | What Skifte does |
|---|---|
| Two or more apps on one screen | Puts them in a **group** with its own hotkey, which brings up the next app |
| Each app needs a different amount of room | Remembers a separate arrangement for each choice |
| Switching interrupts your typing | Leaves the keyboard where it was |
| Unread messages hide behind other windows | Shows them in a small **island** at the top of a screen |
| A restart scatters every window | Saves and restores **startup layouts** across screens and virtual desktops |

---

## Quick start

**1. Download**

Get `Skifte-…-windows-x64.zip` from the [latest release](https://github.com/LocallyInsaneDB/skifte/releases/latest).
You don't need Python or administrator rights.

**2. Unpack**

Right-click the zip, choose **Extract All…**, and put the `Skifte` folder where you want to keep it. Keep its files
together.

**3. Start `Skifte.exe`**

**4. Press `Ctrl+Alt+Space`**

Teams and Outlook are already set up as the first group. Closing the window keeps Skifte in the tray; quit it from the
tray icon.

> **Windows may say it protected your PC**, because the program is not signed. Check the download against its `.sha256`
> file if you like, then choose **More info** and **Run anyway**. On a work computer, ask your IT department first.

**Update:** quit Skifte and replace the folder. Your settings are kept in `%LOCALAPPDATA%\Skifte`.

**Remove:** quit Skifte, then delete the folder and `%LOCALAPPDATA%\Skifte`.

### Run from source

With [Python](https://www.python.org/downloads/) 3.11 or newer:

```bat
git clone https://github.com/LocallyInsaneDB/skifte.git
cd skifte
.\setup.cmd
.\skifte.cmd
```

`setup.cmd` creates a Python environment in `%LOCALAPPDATA%\Skifte\venv` and installs the packages in
`requirements.txt`.

---

## Set up your first group

1. On **Groups**, choose **Add a group…**, or **Settings** on an existing one.
2. **Apps**: pick the apps. A group can also hold one particular window, such as a single browser window.
3. **Hotkey**: press the keys you want, then choose what they do:

   | Choice | Result |
   |---|---|
   | Flip between them, each in its own spot | The next app comes forward and every app moves to its place for that choice |
   | Flip between them, all in one spot | The apps share one place, and only the one on top changes |
   | Hide and show them all together | The whole group is tucked away, then brought back |

4. **Where they go**: drag the boxes on a to-scale picture of the screen. Edges snap to halves, thirds and each other;
   hold `Alt` to place them freely. Drag the grid to another monitor to move the group there.
5. **Animation**: glide, bounce, dip, zoom, slide or none.
6. **Save**.

<img src="docs/images/arrange.png" alt="Arranging Teams and Outlook on a vertical screen" width="820">

---

## The island

A small capsule at the top of a screen shows the apps you watch and their unread counts. It opens for a few seconds
when something comes in. Clicks go straight through it, and it is left out of screen sharing and recordings.

<img src="docs/images/island.png" alt="The island at rest and open, with its settings" width="820">

For each app, choose what makes it open:

| Trigger | When |
|---|---|
| Unread count | The number on the app's taskbar icon goes up |
| Notifications | The app sends a Windows notification, optionally only if it contains certain words |
| Asks for attention | Its taskbar button flashes |
| Title changes | For example *Connected* to *Disconnected* |
| Closes | Its window closes |

---

## Startup layouts

<img src="docs/images/startup-layout.png" alt="A saved layout drawn on three monitors" width="820">

1. Open your apps and place them where you want them.
2. On **Startup layout**, choose **New…** and name the layout.
3. Untick any window you don't want back.
4. After a restart, pick the layout and press **Restore**.

Restore starts the apps that are missing, then moves each window to its screen, position and virtual desktop. It keeps
watching for a while, because many apps move their own window when they finish loading.

For Edge, Chrome and Brave, a layout also remembers the page each window shows. Add the other tabs under **Pages…**.

---

## Mouse gesture

With a Logitech mouse that has a gesture button, up and down can switch the group under the pointer:

1. In Logi Options+, assign gesture **up** to `Ctrl+Alt+Shift+Page Up` and **down** to `Ctrl+Alt+Shift+Page Down`.
2. In Skifte, open **Settings** and choose **Check again**. It confirms when both directions are set.

Mice with haptics, such as the MX Master 4, can also give a tap when the switch happens.

---

## Command line

| Command | Purpose |
|---|---|
| `skifte` | Open the window |
| `skifte screens` | List the screens, with the names Skifte uses |
| `skifte windows` | List the windows a layout would save |
| `skifte activity` | Show Teams and Outlook activity as Skifte sees it |
| `skifte layouts` | List the saved layouts |
| `skifte save NAME` | Save the current windows as a layout |
| `skifte plan NAME` | Show what a restore would do, without starting or moving anything |
| `skifte restore NAME` | Restore a layout |
| `skifte swap GROUP [ANIMATION]` | Switch a group, as its hotkey does |
| `skifte check` | Show which Windows features Skifte can use on this PC |
| `skifte show` / `skifte quit` | Bring up or close the running Skifte |

In the download, the command is `skifte-cli.exe`: `.\skifte-cli.exe screens`, for example. From source, use
`.\skifte.cmd`.

---

## What it reads and stores

Skifte's own code makes no network connections. Running from source downloads packages from PyPI during setup.

| Reads | Why |
|---|---|
| Window titles, positions and program paths | To find, move and restore windows |
| The Windows notification database, read-only | For unread counts and notification text |
| The address of the active tab in Edge, Chrome and Brave, when you save a layout | To open the page again |
| Logi Options+ settings, read-only | To check the gesture button |

Settings, layouts and a log are plain files in `%LOCALAPPDATA%\Skifte`. **They can contain window titles, web addresses
and notification text, so check them before sharing them in an issue.**

It uses ordinary Windows hotkeys. There is no keyboard hook, simulated typing or code injected into other apps.

---

## Tests

```bat
"%LOCALAPPDATA%\Skifte\venv\Scripts\python.exe" -m unittest discover tests
```

They cover hotkey parsing, placement when screens move or shrink, title changes, word filters and page addresses.
Switching and restoring real windows is checked by hand.

---

## Repository layout

```
.
├─ setup.cmd                 creates the Python environment
├─ skifte.cmd, skifte        launchers for cmd/PowerShell and Git Bash
├─ skifte.py                 command line
├─ skifte_app.py             main window, tray, hotkeys and group settings
├─ skifte_core.py            Windows calls: screens, windows, activity, layouts
├─ skifte_arrange.py         the arrangement editor
├─ skifte_map.py             the monitor map
├─ skifte_motion.py          switch animations
├─ skifte_island.py          the island
├─ skifte_islandpage.py      the island's settings page
├─ skifte_pages.py           browser pages in layouts
├─ skifte_mouse.py           reads the gesture setup
├─ skifte_haptics.py         taps in haptic mice
├─ packaging/                recipe and licenses for the download
├─ docs/images/              screenshots
├─ tests/                    unit tests
└─ tools/make_screenshots.py regenerates the screenshots
```

The screenshots show the real interface with made-up screens and activity. Run `tools/make_screenshots.py` after
changing the interface; it doesn't read your own windows or settings.

---

## Known limitations

- **Restore does not always place every window.** Some apps open slowly, or under another title. The panel shows which
  windows were missed and why.
- **File Explorer folders are not reopened.**
- **Only the active tab's address is saved.** Other tabs have to be added by hand.
- **Outlook has no unread number.** The new Outlook doesn't give Windows one, so Skifte counts notifications since you
  last looked at it.
- **Some features rely on undocumented parts of Windows**: the notification database, and moving windows between
  virtual desktops. A Windows update can break them.
- **Used daily on one Windows 11 PC.** Other setups are untested.

---

## Requirements

- Windows 11
- Python 3.11 or newer, only to run from source (developed on 3.12)
- New Teams and new Outlook for the ready-made group; other apps work in groups you add

---

## License

[MIT](LICENSE). The download also contains [third-party software](packaging/THIRD-PARTY.md) under its own licenses. Skifte is an independent project, not affiliated with Microsoft or Logitech.
