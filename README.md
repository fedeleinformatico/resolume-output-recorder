# Arena Recorder

🇮🇹 [Leggi in italiano](README.it.md)

Records the **Advanced Output screen of Resolume Arena 7.16 to a file**,
already mapped and warped (slices, masks, output transformation) — something
Arena 7.16's built-in Record doesn't do. Arena itself is not modified or
updated.

- Windows: receives via **Spout** · macOS: via **Syphon** · both: also via **NDI**
- GUI (`arena_rec_gui.py`) and command line (`arena_rec.py`), same engine
- Lossless master first, then a single transcode for playback devices
  (`transcode_wave.py`)

![Arena Recorder receiving Arena's output over NDI](docs/screenshot.png)

Typical use: you've built a show in Arena for an LED wall or projection
mapping and need a playback file of exactly what the output screen shows, to
run on a standalone media player or to archive.

> Not affiliated with or endorsed by Resolume. The GUI and code comments are
> in Italian; this README covers installation and use.

## Test status

| What | Status |
|---|---|
| Engine, FFmpeg pipe, constant frame rate, all codecs, GUI | tested on Mac with the TEST signal |
| UtVideo bit-identical to the signal | verified (zero difference) |
| Syphon from Arena 7.16 (Mac) | tested: 1920×1080, upright, correct colours |
| Windows exe (CLI, codecs, transcode) | tested with the TEST signal |
| Windows exe GUI on screen | **not yet tested** |
| Spout from Arena (Windows) | tested |
| NDI from Arena (Windows) | tested; clean 50 fps also with a test sender on Mac and Windows |

Reports from other setups (GPUs, Arena versions, resolutions) are welcome.

## Install

**Windows** (Python 3.11+ from python.org):
1. Double-click `install_win.bat`
2. FFmpeg: `winget install Gyan.FFmpeg`, or put `ffmpeg.exe` and
   `ffprobe.exe` in a `bin\` folder next to the scripts.

**Windows without Python (exe)**: on a PC with Python run `build_win.bat`.
It creates `dist\ArenaRecorder\` with `ArenaRecorder.exe` (GUI),
`arena_rec.exe` and `transcode_wave.exe`; copy the folder as is to the show
PC. Put `ffmpeg.exe` and `ffprobe.exe` in `dist\ArenaRecorder\bin\` or on
the PATH.

**macOS** (12 or later): double-click `install_mac.command`; FFmpeg with
`brew install ffmpeg`.

## Setup in Resolume

1. **Frame rate**: set Arena to the same frame rate as the file (25 or 50).
   If Arena runs faster, the recorder drops the extra frames ("dropped"
   counter) and motion may look less smooth. Check the "incoming" value.
2. Output → Advanced: **duplicate** the screen you want to record, so the
   mapping stays identical.
3. Set the duplicate's output to **Spout** (Windows) or **Syphon** (Mac), at
   the same resolution as the original screen.
4. The sender appears as "Screen 1" (or the screen's name) from Arena.

### Spout/Syphon or NDI?

| | Spout / Syphon | NDI |
|---|---|---|
| Quality | identical to the signal | compressed (SpeedHQ, 4:2:2, 8-bit): in testing max difference 3 levels out of 255, sharp edges |
| GPU | Arena and recorder must share the same GPU | any machine on the network |
| Load on Arena | minimal | higher (compresses every frame) |
| Lossless master | yes | no: use `prores` or `h264` |

For NDI, choose **NDI** as the duplicate screen's output; it appears as
"NDI - PCNAME (screen name)". The NDI library comes with the `cyndilib`
package (free, not open source): no need to install NDI Tools.
NDI® is a registered trademark of Vizrt NDI AB.

## Usage

**GUI**: `ArenaRecorder.bat` / `ArenaRecorder.command`. Pick the source,
check in the preview that the mapping is there (and not upside down — if so,
tick *Capovolgi* / flip), choose frame rate, codec and file, then REC and
STOP.

**Countdown** (default 5 s): recording starts after a countdown with a big
number on the preview and a beep every second, so you can fire the
composition in Arena by hand exactly when the file starts. FFmpeg is already
running during the countdown, so recording starts instantly at zero. STOP
during the countdown cancels without writing a file.

**Command line** (Windows: `.venv\Scripts\python`, Mac: `.venv/bin/python`):

```
python arena_rec.py --list
python arena_rec.py --sender "Screen 1" --fps 50 --codec utvideo --out D:\rec\wave.avi
python arena_rec.py --sender TEST --fps 50 --codec prores --duration 60 --out test.mov
```

Options: `--flip`, `--duration N`, `--countdown N`, `--overwrite` (without
it, an existing file is never touched). `Ctrl+C` stops and closes the file.

### Codecs

| Name | File | Notes |
|---|---|---|
| `utvideo` (default) | .avi | Bit-identical RGB: the true lossless master. Large files. |
| `lossless` | .mkv | x264 qp 0 4:4:4. Smaller, but RGB→YUV rounds by 1–2 levels. |
| `prores` | .mov | ProRes 422 HQ. Near-transparent, easy to edit. |
| `prores4444` | .mov | ProRes 4444, no alpha. |
| `h264` | .mp4 | H.264 High, high quality but **lossy**: not a master. Plays directly on many hardware players. Width and height must be even. |

Audio is not recorded.

The GUI shows what each codec is for, and the hints panel adapts to it:

<p>
  <img src="docs/codec-prores.png" alt="ProRes 422 HQ" width="49%">
  <img src="docs/codec-h264.png" alt="H.264" width="49%">
</p>

### Counters

- **dup**: frames repeated because Arena didn't send a new one in time
- **dropped** (*scartati*): Arena is faster than the file's frame rate
- **lost** (*persi*): frames skipped before reaching the recorder (Spout
  only; Syphon has no such counter, so on Mac it stays at 0)
- **queue full** (*coda piena*): FFmpeg or the disk can't keep up

A clean recording has all four at zero.

## Transcoding for playback devices

```
python transcode_wave.py master.avi out.mp4
python transcode_wave.py master.avi out.mp4 --hw nvenc      (NVIDIA GPU)
python transcode_wave.py master.avi out.mp4 --dry-run       (print the command only)
```

Settings come from a JSON preset (codec, profile, pixel format, size, fps,
bitrate or CRF, GOP, extra FFmpeg args). Two presets are included, written
for Waves System ID-AL VP320 / VP330 players (from their datasheet):

- `wave_player.json` (default): H.264 High@L5.1, up to 1080p60 / 4K30
- `wave_player_hevc.json`: H.265 Main10@L5.1, up to 4K60

Copy one and edit it for your own player. ProRes and UtVideo are rarely
supported by hardware players: the master almost always needs converting.

## Troubleshooting

- **Sender not found**: is Arena running? Does the duplicate screen really
  output Spout/Syphon? Press *Aggiorna* (refresh) or run `--list` again. On
  Windows, Arena and the recorder must run on the same GPU.
- **Wrong resolution**: the file takes the sender's resolution, i.e. that of
  the duplicated screen in Advanced Output: fix it there. If it changes while
  recording, the recorder stops with an error.
- **Slow disk** ("queue full" or "dup" rising): record to an NVMe SSD, not a
  full system disk or slow USB. At start the recorder prints the expected
  MB/s and available minutes. Or use `prores`.
- **"Incoming" differs from the chosen frame rate**: fix Arena's frame rate
  (see Setup, step 1).
- **Upside-down image**: *Capovolgi* / `--flip`. On Mac the Syphon texture is
  already flipped upright; on Windows check on first use.

## Requirements

Python 3.11+, FFmpeg, and: `numpy`, `SpoutGL` (Windows) or `syphon-python`
(macOS), `cyndilib` (NDI). See `requirements-win.txt` / `requirements-mac.txt`.

## Contributing

Issues and pull requests welcome, in English or Italian — especially test
results on other setups and presets for other media players.

## License

[MIT](LICENSE). Third-party libraries keep their own licenses (NDI runtime
via `cyndilib` included).
