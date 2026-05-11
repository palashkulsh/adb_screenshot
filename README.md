## ADB Screenshot GUI (Python)

Small Python GUI that captures a screenshot from an Android device connected via ADB using:

`adb exec-out screencap -p`

### Features

- **Unique filenames** for every capture (timestamp + counter)
- **Default save directory**: `~/adb_screenshots`
- **Browse** to choose a different directory

### Requirements

- Python 3 (includes `tkinter` on most Linux distros)
- Android platform-tools (`adb`) installed and on your `PATH`
- A device connected via USB (or network ADB) and authorized

### Run

```bash
python3 adb_screenshot_gui.py
```

If `tkinter` is missing on Debian/Ubuntu:

```bash
sudo apt-get update && sudo apt-get install -y python3-tk
```


