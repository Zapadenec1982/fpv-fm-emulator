# Changelog

Versions follow [semantic versioning](https://semver.org): `MAJOR.MINOR.PATCH`.
While the number starts with `0.`, the tool is still a bench instrument under
active development — the minor number moves whenever behaviour on air, or the
meaning of a setting, changes.

The version lives in one place, `fpv_emulator/__init__.py`. **Bump it together
with the entry below** — a test fails if the two disagree, because the point of a
version is to answer "what exactly do you have running?" from a screenshot or a
pasted log, and a number that lags is worse than none.

Shown in the window title and the first line of the event log, in the startup
error dialog, at the top of `probe`, and via `--version`.

---

## 0.14.0 — 2026-12-30

### Changed
- **GUI: only settings a real signal has.** «Deviation», «AC coupling», «Inverted video»,
  «CCIR 405 pre-emphasis» and «Color burst» are gone: they could be set so that no detector
  takes the signal for video. «Sound» is gone too: a drone sends video only. The deviation
  is always 7 MHz, as the GUI opened with, and what an older version saved for these fields
  is ignored. The command line and scenarios keep them all.
- **GUI: the sample rate is chosen by the signal.** 20 MSPS as before; on a Pluto
  27 for NTSC60, whose colours were off at 20, and up to 61.44 for the wide digital links. A
  file keeps the field, under «File output». The rates above 20 MSPS were not tried on a board.
- **GUI: a digital link goes out only where DJI drones send video**, by «DJI band» and «DJI
  channel». 5.8 GHz, from DJI's specifications: 5768.5, 5804.5, 5839.5 MHz (O3), 5768.5,
  5789.5, 5814.5 MHz (O4), 5794.5 MHz for the wide ones. 2.4 GHz: 2420.5, 2440.5, 2460.5 MHz,
  as recorded from an Air 3S, 2437.5 MHz for the wide ones. 5.1 GHz, O4 only: 5200 MHz. The
  last two are the middle of the ranges certified with the FCC, not recorded channels. A
  HackRF is offered only the widths that fit in its 20 MSPS.
- **GUI: a field that does not apply is not shown**, instead of greyed out: the settings of
  the other backends, the video settings of a digital link. «HW range» moved to «Output». The
  lowest carrier is 900 MHz, the lowest channel of `bands.yaml`.
- The scenario `static_dji15` moved from 5780 to 5768.5 MHz, channel 1 of the O3.
- **GUI: a Pluto is offered only the link widths it can send.** Up to 18 MHz at first, which
  a board that stops at 30.72 MSPS takes too. The board says at every Start which rates it
  takes, and the GUI remembers it: on one that takes 61.44 MSPS the 36 and 46 MHz links are
  offered after the first Start.

### Fixed
- **Linux: the GUI did not start after the disk got another NTFS driver** («Environment not
  found»). `setup.sh` made `.venv-linux` of symbolic links, and `ntfs-3g` does not read those
  made by `ntfs3`. It puts copies of Python there now. An environment that has lost its links
  is rebuilt by running `setup.sh` again.
- **GUI: the window opened with colour bars beside a digital link.** It shows noise now, as
  when the link is chosen by hand, and the first picture of a file that was left in the field.
- **A DJI-like link that was on air was reported as «The transmitter did not start».** The
  check listened for 4096 samples, 0.24 ms at 17 MSPS, and the O4 link is silent for 2 of every
  2.5 ms: in a simulation it heard only the pause in 70 % of the looks, and all three attempts
  failed in 35 % of the Starts. It now listens for 3 ms, longer than one period.
- **Stop could leave such a link on air**, for the same reason: on a board that plays a
  destroyed buffer on, the pause was taken for silence. Found in the code and reproduced in a
  test, not seen on a board.

## 0.13.2 — 2026-12-30

### Fixed
- **GUI: the mouse wheel no longer changes the settings it passes over.** Scrolling the
  settings column with the pointer on a field turned that field: «Deviation» went from 7 to
  0.1 MHz in seven clicks, which leaves 99 % of the power in 0.1 MHz, a carrier with next to
  no video, and the value was saved for the next start. The channel, the AC coupling and
  every other box of the column could move the same way. The wheel now only scrolls.
  **Check «Deviation» after updating**: a value changed this way stays saved.

## 0.13.1 — 2026-12-30

### Fixed
- **The digital link went out 12 dB under the FM video.** A burst kept 18 dB between its RMS
  and the top of int16 where 12 are enough; it is now 6 dB under the FM carrier at the same
  power setting, and its peaks still fit. On the air at 5780 MHz the scanner it is made for
  found nothing digital at all, so a weak signal is the likely reason; not yet checked again.
- **GUI: in scenario mode the band, channel and carrier fields are locked.** A scenario sends
  on the carrier of its file, and a channel picked there went nowhere. The tooltip says to
  choose «Manual carrier (static)» for a link on a channel of one's own.

## 0.13.0 — 2026-12-29

### Added
- **A digital link like DJI's.** `--link dji15|dji30` and `--link-width-mhz` (YAML `link:`,
  `link_width_mhz:`; GUI «Link», «Link width») send OFDM with random data instead of the FM
  video, to test a scanner without a drone. It has the marks measured on public RFUAV
  recordings and one live drone: 15 kHz subcarriers and 7 symbols in 0.5 ms, 9.5 / 18 / 36 MHz,
  on the air 75 % of the time, one symbol repeated every 0.5 ms across the whole width
  (O3); 30 kHz, 10.9 / 18 / 36.4 / 46 MHz, 0.5 ms bursts every 2.5 ms (O4). The pause
  layout, which symbol repeats and QPSK are assumptions, marked so in the README. No
  picture, no DroneID. The scanner named 27 MSPS files of both DJI15 and DJI30 in every
  window; not checked on the air. The default signal is the FM video, as before.

---

## 0.12.0 — 2026-12-27

### Added
- **A Pluto can hold more of a video.** `--pluto-buffer-mib` (GUI: «Pluto buffer», saved with
  the other settings) sets how much of the board's memory the video takes; the board repeats
  what fits. The default stays 16 MiB, ~0.2 s at 20 MSPS. Tried on a LibreSDR Rev.5 with
  Tezuka v0.3.24 (TX oscillator off, digital loopback, every capture found in the buffer
  sent): 16 to 63 MiB played from start to end, 63 MiB is 0.82 s; 64 MiB and more was
  refused with "Cannot allocate memory". Images and test patterns are not affected.
- A board without room for the buffer now says so at once, instead of retrying three times
  and reporting a busy device.

---

## 0.11.3 — 2026-12-22

### Fixed
- **The GUI no longer crashes on Linux when Start fails.** An error raised while
  transmitting (a board that does not answer, a missing library) reached the event
  log through a lambda, which PySide6 runs on the worker thread. The log widget was
  then written from outside the GUI thread, a segfault in libQt6Gui under a real
  Linux display. The error now arrives through a slot on the window.
- **`gen` and `tx` take a negative number in exponent notation.** Before Python
  3.13 argparse read `-50e3` as the start of another option, so `--cfo-hz -50e3`
  failed with "expected one argument" on 3.11 and 3.12 — the versions setup.sh and
  setup.bat prefer. Any value that begins with a minus and a digit is now a number.

---

## 0.11.2 — 2026-12-22

### Fixed
- **A Pluto "transmitted" and nothing was on air.** The board's transmit oscillator (TX LO)
  can be switched off by something else (the Tezuka web panel has a switch for it, other
  programs do it on exit), and nothing here looked: every setting read back right and the
  buffer played. Start now switches it on, checks for 2 s that the board leaves it on, and
  says so; if the board switches it off again (`tx_power_save` on Tezuka, always on in its
  builds v0.3.5 to v0.3.1415), that is an error instead of silence. Stop leaves it as it
  was found.
- **Stop did not stop a Nano with the Tezuka firmware.** It goes on playing the last buffer
  after that is destroyed, even after the program has disconnected. Stop now switches the
  oscillator off first, then checks, and replaces a buffer that still plays with zeros. The
  same in the command-to-RF measurement of `latency`.
- **The program crashed on Stop with a Pluto** (segmentation fault inside libiio), on boards
  that refuse the interpolating FIR filter, seen on a Nano with the Tezuka firmware. The
  check that the transmitter is really playing left its receive buffer open, and the
  exception kept from the refused filter left the board for the garbage collector, which
  could close the context before that buffer. The buffer is now closed right after the check,
  and kept exceptions no longer hold the board. Without the fix 2 of 3 runs on that board
  crashed, with it 0 of 12 (receive only, nothing transmitted).
- A retry after `tx()` fails with "device busy" now really closes the old context first; the
  kept exception used to hold it open.
- **The crash dialog on Linux showed the last warning as the reason** and always advised
  installing libxcb. It now shows where the program stopped and its version; the libxcb
  advice appears only when Qt reports a missing display plugin.

### Documented
- An overview of the features at the top of the README, and new screenshots, in English and
  Ukrainian each.

## 0.11.1 — 2026-12-16

### Added
- **[docs/vtx-calibration.md](docs/vtx-calibration.md)**: the emulator compared with
  recordings of one real VTX in deviation, sync, spectrum, AC coupling, sound and
  pre-emphasis. The recorded transmitter swings about 5.0 MHz; the defaults here are 6 and
  7 MHz. No default was changed.

## 0.11.0 — 2026-12-16

### Added
- **An image or a video file instead of the test pattern**: `--media FILE` on `gen` and
  `tx`, `media:` in a scenario's `signal:` block, **Image/video** in the GUI with a preview
  of the first picture. Off by default. Decoded by an external `ffmpeg`, which has to be on
  the PATH.
  - An image is one loop of the signal, on every backend, like a pattern.
  - Of a video a Pluto repeats what fits its buffer (~0.2 s at 20 MSPS); `hackrf` and
    `soapy` repeat up to 512 MB of it from the computer's memory (~12.8 s and ~6.4 s); a
    file gets as much as `--seconds` asks. It is rendered before going on the air.
  - In the interlaced standards the two fields show two successive moments, as a camera
    delivers them.
  - Checked by OnAir-SDR's receiver (NTSC525 from a video file: no bad fields, the colors
    of the bars within the same limits as for the pattern). The video path of `hackrf` and
    `soapy` has been run against simulated devices only.

### Changed
- The generator of `PAL625` and `NTSC525` was reorganized for this. Their composite differs
  from 0.10.0 by at most 1.2e-7 of its full scale.

## 0.10.0 — 2026-12-16

### Added
- **Three more transmitter effects**, all off by default, on every command that makes a
  signal, in scenarios (`signal:`) and in the GUI:
  - **inverted video** — `--inverted`, `inverted: true`: the sync tip is the highest
    frequency instead of the lowest;
  - **CCIR 405 pre-emphasis** — `--preemphasis`, `preemphasis: true`: ITU-R F.405-1, the
    525- or 625-line curve by the standard. Checked in amplitude and phase against the
    example network the Recommendation prints;
  - **sound subcarrier** — `--sound-mhz 6.0`, `6.5` or `6.0,6.5`, `sound_mhz: 6.5`: an FM
    subcarrier with a 1 kHz tone and ±25 kHz, 27.5 dB below the carrier, the middle of
    what the RTC6705 datasheet gives. The TX filter is widened for it.
  - `--no-inverted`, `--no-preemphasis` and `--sound-mhz 0` switch off what a scenario file
    switches on.
- `tx` prints the transmitter effects that are on, as `gen` does.

## 0.9.0 — 2026-12-16

### Added
- **Interlaced standards `PAL625` (625/50) and `NTSC525` (525/59.94)**, chosen like any
  other standard: `--standard`, `standard:` in a scenario, the GUI's list. The default
  stays the progressive PAL50. They have what the progressive ones simplify away: two
  fields half a line apart, equalising and serrated pulses, finite edges, the nominal
  levels of sync, burst and chroma, and the subcarrier in its exact ratio to the line
  rate — with PAL's 25 Hz offset, V switch and four-field burst blanking.
  - The ratios hold **at any sample rate**: edges are computed in continuous time and
    only the whole loop is rounded to a sample. NTSC525 keeps its colour at 15.36 MSPS,
    where NTSC60 loses it.
  - The buffer is as long as the subcarrier takes to come round: 160 ms in PAL625
    (12.8 MB at 20 MSPS), 66.7 ms in NTSC525 (5.3 MB). Not tried on a Pluto yet.
- Checked with two decoders. OnAir-SDR's receiver locks to both with no bad field (it
  never did to the progressive signals), reads 15625.00 and 15734.26 Hz, and returns the
  colour bars within 1° of hue and 4 % of saturation. AnalG3N's does the same for
  NTSC525; in PAL625 it takes the strongest chroma for FM clicks and washes four of the
  bars out, which is a limit of that decoder.
- A test that pins the default signal to samples taken from v0.6.3.

## 0.8.1 — 2026-12-16

The signal and the options are unchanged.

### Added
- **Closed-loop test through somebody else's decoder** (`tests/test_decoder_loop.py`):
  `gen` writes `color_bars`, AnalG3N's `cvbs_replay` decodes the file, and the eight
  bars must come back in the pattern's colours — PAL50 at 20 MSPS, NTSC60 at 18 and 20.
  The decoder is an external program (`FPV_CVBS_REPLAY` or the PATH); without it the
  three tests are skipped. README, "Tests", says how to build it. Eight deliberate
  faults in the generator were all caught; five of them (a flipped V, U and V swapped,
  a burst 90° off, chroma 20 % or white 10 % low) pass every other test.

### Documented
- **NTSC60 colour depends on the sample rate.** A line is a whole number of samples, so
  only some rates leave the 227.5 subcarrier cycles a line must have. At 13.5 and 18
  MSPS the hue is right to 2°, at 20 it is 10–16° off, and at 15.36 or 30.72 MSPS the
  decoder shows a grey picture.
- **The chroma is paler than the standard**: 71 % of the nominal saturation in PAL50 and
  67 % in NTSC60, measured against the burst.

## 0.8.0 — 2026-12-16

### Added
- **Controlled impairments for files**, all off by default and only for `--backend file`
  and `gen` — nothing of this goes on air. In a scenario's `file:` block, as CLI flags
  (with `--scenario` they override the file key by key), and in the GUI's **File
  output** group, which shows for the `file` backend only.
  - `cnr_db` — white noise at a given carrier-to-noise ratio. It is quoted in 17 MHz,
    as in OnAir-SDR; `cnr_bw_hz` changes the bandwidth, `seed` the noise.
  - `cfo_hz`, `drift_hz_s` — carrier offset and its linear drift. An offset that folds
    the signal over the edge of the band draws the aliasing warning.
  - `seconds` — length of the file; until now it was always one frame. Long files are
    written in blocks, and Stop or a full disk leaves no half-written file behind.
- Checked: the ratio measured from the files is within 0.05 dB of the one asked for at
  15.36 and 30.72 MSPS, and the noise after an FM discriminator is within 0.02 dB of
  theory at 20–30 dB. AnalG3N's CVBS decoder (PAL50 `color_bars`, 15.36 MSPS, three
  seeds) locks at 11 dB and up, never at 9 dB, and at 10 dB it depends on the seed.

### Changed
- The GUI's settings scroll when the window is too low for them. Power, mode and
  Start/Stop stay in place below, and the window opens as tall as the screen allows.
- `gen` reports a bad value as a message instead of a traceback, and so does `tx` when
  a file cannot be written.
- A sweep with pauses into a file writes the (identical) file once, not on every hop.

Without the new options the files are byte-identical to 0.7.0.

## 0.7.0 — 2026-12-16

### Added
- **AC-coupled transmitter, off by default.** A real VTX has a capacitor at its video
  input: the long low pulses of the vertical sync push the baseline up, and it creeps
  back. `ac_tau_ms` sets the time constant — in a scenario's `signal:` block, as
  `--ac-tau-ms` on every CLI command that makes a signal (with `--scenario` it
  overrides the file), and as **AC coupling** in the GUI. The frame still tiles
  without a step, so it works in the Pluto's cyclic buffer too.
  - **About 13 ms is what a real transmitter showed**, 10–20 ms being plausible:
    fitted to the sync-tip drift in the recordings `s8_1`, `s8_6` and `b5_0c` of
    [shramko-analog-fpv-link](https://github.com/AndriiShramko/shramko-analog-fpv-link)
    (CC BY 4.0). One transmitter, NTSC, clips shorter than a field. The shift is about
    3 % of the sync height there and lasts the whole field, not a few lines.
  - Checked with AnalG3N's CVBS decoder (PAL50 `color_bars`): it holds the picture at
    13, 3 and 1 ms, and never finds the vertical sync at 0.3 ms, where the shift is as
    high as the sync pulse.
- The signal with the option off is bit-identical to 0.6.4.

## 0.6.4 — 2026-12-16

### Added
- **Linux launchers.** `setup.sh` builds the environment and `run_gui.sh` starts the
  GUI; a failure at startup is shown in a dialog, because a shortcut has no terminal.
  The environment is `.venv-linux`, so a dual-boot computer can keep one project
  folder with the Windows `.venv` beside it.
- **A shortcut with an icon** in the application menu and on the desktop, made by
  `setup.sh`. `scripts/install_shortcut.sh` recreates it after the folder is moved,
  `--remove` deletes it. The window itself now has the icon on every system.

### Fixed
- **A fresh setup could not reach a Pluto.** `requirements-hw.txt` asked for
  `pylibiio>=0.24` and now received 1.0, which refuses to load the libiio 0.x that
  the project is written for and tells you to install. It is held below 1.
  Re-run setup if `import iio` says "libiio version 1.x required".

## 0.6.3 — 2026-10-21

### Documentation
- **The READMEs describe the HackRF everywhere it applies**, not only in its own
  section: the title and the signal chain name it, Windows setup says to run
  `scripts\fetch_hackrf.py` once, the GUI tour lists its serial and amplifier and
  that only the selected backend's settings can be edited, the DSP section says the
  HackRF loops the frame on the host, the CLI examples include it, and `soapy` no
  longer reads as the way to a HackRF. The test count is 252, and what the HackRF
  tests cover is listed.
- **A new screenshot**, taken on the bench while a HackRF transmitted on 7250 MHz.
- `requirements-hw.txt` and the end of `setup.bat` now say a HackRF needs nothing
  from pip and no SoapySDR — they still sent it to PothosSDR.
- The window title says "Pluto+ and HackRF".

## 0.6.2 — 2026-10-21

### Changed
- **What a HackRF does above 6 GHz, measured on this bench.** At maximum power
  (0 dB, RF amplifier on) the detector saw the carrier at 6500, 7000 and 7250 MHz —
  the whole stretch the firmware tunes to. The GUI now says so where it matters: the
  readout for a carrier above 6 GHz on the `hackrf` range, and the note logged when
  `hackrf` is chosen. The READMEs record it too, with the board it was measured on.
  The run's own warning above 6 GHz is unchanged: power up there is not guaranteed,
  and a detector that misses it still says nothing about the detector.

## 0.6.1 — 2026-10-21

### Changed
- **HackRF: carriers above 6 GHz, up to 7250 MHz.** That is where the firmware stops
  tuning (MAX_HP_FREQ in tuning.c); 6 GHz is only the rated range. It is
  unofficial and it is said so: Great Scott Gadgets call the One "quite lossy above
  6.1 or 6.2 GHz", and a maintainer says to expect "little or no output power"
  (greatscottgadgets/hackrf#1435). Each carrier above 6 GHz is warned about once per
  run — a detector that does not see it says nothing about the detector — and the
  readout says so for the `hackrf` HW range. The Pluto presets are unchanged.
- **Above 7250 MHz a HackRF run is refused.** Current firmware does not refuse such a
  frequency: it clamps it to 7250 MHz, which would put the carrier somewhere other
  than where the run says it is. (This board's firmware refuses it outright —
  checked: 7250 MHz tunes, 7251 does not.)

### Fixed
- **The HackRF's baseband filter was narrower than the signal.** libhackrf's
  `hackrf_compute_baseband_filter_bw()` rounds DOWN, so the 16.9 MHz the colour
  profile occupies got the 15 MHz filter and lost its outermost sidebands. The
  narrowest filter that still passes the signal is now chosen (20 MHz there).

## 0.6.0 — 2026-10-06

### Added
- **HackRF One as its own backend, `hackrf`** — in the GUI's backend list, in
  `tx --backend hackrf` and in `probe --device hackrf`. It talks to libhackrf
  directly (ctypes), so it works without SoapySDR, which had no installer path on
  Windows short of PothosSDR. The frame is looped on the host by libhackrf's
  transfer callback; retuning, power and frame changes apply on air.
- **Power keeps its meaning on a HackRF:** one slider dB is one dB from the maximum —
  0..−47 dB on TXVGA, 0..−61 dB with the new **RF amplifier +14 dB** switch (GUI)
  or `--amp` (CLI). The amplifier is switched on only when TXVGA alone is not
  enough. (`soapy` still stretches −89..0 over the device's range.)
- **A HackRF serial** field / `--serial`, for a bench with more than one board.
- **The GUI offers only what the selected backend reads.** With `hackrf`: no Pluto
  URI, no firmware profile, no AD9363/AD9361 range, the sample rate tops out at
  20 MSPS and the power slider at -47 dB (-61 dB with the amplifier). With `pluto`:
  no HackRF serial, amplifier or range, and the usual 61.44 MSPS / -89 dB. A field
  the sink ignores, left editable, reads as a setting that applied.
- **«Probe HackRF»** reads the board, firmware and serial, and selects the new
  `hackrf` HW range (1 MHz – 6 GHz).
- **`scripts/fetch_hackrf.py`** fetches libhackrf, libusb and libwinpthread for
  Windows from conda-forge, checks each against a pinned sha256 and puts only the
  DLLs into `third_party/hackrf` (gitignored — they are not redistributed here).

### Notes
- A sample rate outside 2–20 MSPS is refused at Start, not adjusted, for the same
  reason as on the Pluto: the line timing is generated for the rate asked for.
- A stream that libhackrf drops (USB error, unplug) is reported through the error
  channel and stops the run, instead of leaving a silent board looking armed.
- A process killed mid-transmission can leave a HackRF stuck in TX; it then answers
  "not found" until RESET. The open error says so.

## 0.5.3 — 2026-09-25

### Fixed
- **Nothing could transmit over `usb:`.** Opening a board took two IIO contexts at
  once — one to identify the board and read its layout, then pyadi's own — and over
  USB a board takes ONE at a time. pyadi's open failed with a bare `No device found`
  every time. A network link takes two, which is why it went unseen. The inspection
  context is now closed before pyadi opens its own; the same fix is in `bench-tx`.
- **The probe's range check vanished over USB, without a word.** Same cause, and the
  summary of a board that had answered never showed an error, so `TX LO` and
  `Direct 5.8 GHz` were simply missing. It now says `TX range check failed: …` with
  the details.
- **A missing libiio read as a missing board.** A freshly installed Windows without
  libiio printed `Pluto not found (…): TypeError: LoadLibrary() argument 1 must be
  str, not None` — which sends people to check a cable that is fine. pylibiio is
  only a ctypes wrapper, and without the native library `import iio` raises that
  TypeError rather than ImportError (on Linux and macOS an AttributeError). The
  probe, Start and `bench-tx` now all say that libiio is not installed on this
  computer, which version to install (the one pylibiio was written for — not 1.x,
  which heads the release page) and where to get it. A libiio that is present but
  unusable is named, with its path.
- **A board that does not answer is described in words.** On Windows libiio reports
  every failed open as `OSError: [Errno 0] No error`, and pyadi reduces them all to
  `No device found`. The probe and Start now say `nothing answers at 192.168.2.1`,
  look at what is on the USB bus, and say what to do: `Set the URI to usb:` when the
  board is there (the address `usb:1.6.5` changes on every replug; `usb:` follows the
  board), the Pluto USB network adapter in Device Manager when that is what failed
  to start, the cable and the drivers when nothing is visible. Start no longer asks
  a silent board twice — pyadi would repeat the same open after the same timeout.
- Both READMEs say that transmitting on Windows needs two installers from Analog
  Devices once per computer — the Pluto USB drivers and libiio 0.25 — which
  `setup.bat` cannot provide, and which a reinstalled Windows needs again.

---

## 0.5.2 — 2026-08-10

### Fixed
- **`setup.bat` destroyed itself on a machine where it had never run.** It printed
  `'ho' is not recognized`, `'errorlevel' is not recognized` and so on, then gave up.
  cmd.exe tracks its position in a batch file by BYTE offset, and under `chcp 65001`
  a multi-byte character makes it resume two bytes late on every following line —
  so `echo` was read as `ho`. The file contained three em dashes. Both launchers are
  pure ASCII now, and a test enforces it.
- **`.bat` files are pinned to CRLF** via `.gitattributes`. A GitHub ZIP hands out
  exactly what the repository stores, and these were stored with LF — which cmd.exe
  also mis-parses. Nobody saw it because on a `git clone` they are converted on
  checkout; the ZIP download the README recommends does not do that.
- **`setup.bat` finds a Python that is not on the PATH.** It falls back to the `py`
  launcher, which the python.org installer always provides — "Add python.exe to
  PATH" is the box people miss, and it is exactly how a machine ends up with Python
  installed and setup unable to find it. It also prints which interpreter it used,
  and says that 3.11 or 3.12 is the safe choice.

---

## 0.5.1 — 2026-08-10

### Fixed
- **A `.venv` copied from another computer now says so.** Moving the project folder
  to a second PC with `.venv` inside gave a forty-line numpy C-extension traceback
  ending in `No module named 'numpy._core._multiarray_umath'` — which reads as a
  broken program, not a mismatched environment. It cannot be copied: it records the
  path of the Python that built it and holds binaries compiled for that exact
  version.
  - `run_gui.bat` now imports numpy as well as PySide6. PySide6 ships stable-ABI
    wheels that import under any Python, so the old check passed and let the GUI
    start and then die inside numpy.
  - `setup.bat` rebuilds a `.venv` whose numpy does not import. `python -m venv`
    leaves an existing directory alone, so running setup again would have changed
    nothing — the advice everyone gives first.
  - The startup dialog recognises the mismatch and says to delete `.venv`, instead
    of the generic "run setup.bat again" that is wrong in this exact case.
- Both READMEs say not to copy `.venv`, and that a Python released in the last few
  months often has no numpy or PySide6 wheels yet.

---

## 0.5.0 — 2026-08-10

Found by an adversarial review of the claim that a hard-coded 20 MHz transmit
filter was merging the two multi-drone carriers. **That claim was wrong** — the
filter is symmetric about the LO and both carriers sit at the same offset, so it
attenuates them equally to within 0.05 dB and cannot turn two targets into one.
The setting was a real defect for a different reason.

### Changed
- **The transmit filter width now comes from the signal, not from the sample rate.**
  It was `min(fs, 20e6)` in the GUI and the CLI, while the same codebase wrote
  `min(fs, 40e6)` on the measurement path — a number nobody in the project believed
  in. It is now `2 x furthest carrier + occupied bandwidth`, capped at 0.9·fs and at
  the AD9361's real 40 MHz TX ceiling. The span between carriers is the wrong
  quantity: two drones at 0 and +18 MHz span the same 18 MHz as a pair at ±9 and
  need twice the filter.
  At today's ±9 MHz this is worth a fraction of a dB. It matters for what comes
  next: with the old cap, widening the split to ±16 MHz at 61.44 MSPS would have
  come back several dB down and been read as "spreading them out does not help".
- A filter wider than the board allows is clamped and stated, not refused. Nothing
  in the buffer depends on it — unlike the sample rate, where a substitution moves
  the 15.625 kHz line rate the detector matches on.

### Fixed
- The GUI readout asked `is_color_pattern()` about the joined name
  `"color_bars+color_bars100"`, which is not a pattern, so it used the monochrome
  video bandwidth and understated multi-drone occupancy by 7.9 MHz — enough to
  withhold its own "wider than the sample rate" warning on exactly the colour
  multi-drone runs.
- `multi_drone.yaml` and both READMEs still said 30.72 MSPS is the ceiling and that
  61.44 is rejected. True of the Pluto+, false of the Nano on Tezuka, and precisely
  the comment that would stop the wider split from being tried.
- The test fixture published 56 MHz as the TX bandwidth ceiling. That is the RX
  figure; ADI's driver halves `tx_rf_bandwidth` and clamps the result to 20 MHz, so
  40 MHz is the widest the part takes. The fixture would have blessed a value a real
  board refuses.

### Added
- The applied filter width is in `info()`. It appeared in no log, no readout and no
  diagnostic before.

---

## 0.4.0 — 2026-08-10

### Fixed
- **The shipped scenarios transmitted a signal no detector was going to recognise.**
  `static_R1`, `power_ramp_R4` and `sweep_raceband` ran at **8 MSPS** with a
  monochrome pattern, and `sweep_allbands` at 10 MSPS with `multiburst`. All four
  date from before the colour work and were never revisited, so on the bench they
  showed no picture while manual mode was fine. Every scenario now uses the profile
  that is actually recognised: `color_bars`, at least 20 MSPS, 7 MHz deviation.
  Measured: one carrier is 11.9 MHz wide at −30 dB, and at 30.72 MSPS the two-drone
  case still folds only 0.49 % past 0.45·fs with the carriers 66 dB apart.

### Changed
- The default deviation is 7 MHz, in the GUI and for a scenario that omits it. It
  was 6.

### Added
- A scenario below 20 MSPS now warns and says why — the colour subcarrier aliases
  and the occupied bandwidth is too narrow, so the carrier reads as strong and is
  not recognised as video. A narrow signal is not an error, which is exactly why
  nothing said anything for months. A test also asserts that nothing we ship trips
  the guard.

---

## 0.3.1 — 2026-08-10

### Added
- Two multi-drone scenarios that make "the detector reported one target" mean
  something. On its own that result cannot tell "the second carrier is not on air"
  from "the detector only reports the strongest", and a spectrum analyser is not
  always at hand.
  - `multi_drone_swap` — the same pair with the levels mirrored. Run it straight
    after `multi_drone`: if the reported frequency moves, both carriers are
    radiating and the question is the detector's, not the signal's.
  - `multi_drone_equal` — both targets at the same level. `multi_drone` makes the
    second one 6 dB weaker to stand for a drone further away, which at 5.8 GHz —
    where the Pluto output is weakest — can put it under the threshold on its own.

---

## 0.3.0 — 2026-08-10

### Added
- **A «Verbose» switch beside the event log.** Notes about how the board had to be
  configured — the FIR filter being dropped, a firmware profile contradicting the
  board — are true on every run for a board that always needs them, and noise by
  the third Start. They now appear once per session, or on every run with the
  switch on. Anything meaning "what is on air is not what you asked for" is never
  filed away: aliasing, a transmitter that did not start, a rate that does not fit.
  The distinction is a warning class, not a text match.

---

## 0.2.1 — 2026-08-10

Found by an adversarial review of 0.2.0: 29 candidate findings, 26 refuted, 3 real.

### Fixed
- **A restored dry run no longer looks like a transmission.** Because the backend
  is remembered now, an operator whose last session used `null` reopened the GUI
  with `null` still selected — and the restore replaced the event log immediately
  after the "nothing goes on air" warning was written into it. They would press
  Start and read a log identical to a real run. The log is now only replaced when
  the snapshot actually carries one, which is the language-rebuild case it was
  written for.
- **The Ukrainian startup-failure dialog was half English.** Its title and trailer
  were translated, the message and the hint were not — because they are passed as
  arguments to `_show_error()` rather than sitting inside a `t()` call, and the
  test that guards the catalogue could not see them. It sees wrapper arguments now.
- The notice that a board refused the FIR filter repeated on every arming retry.
  It is reported when the answer *changes*, so a board that starts refusing between
  opens is still announced.

- A test that timed genuine randomness to prove the inter-trial pause is
  jittered, and failed about once in 140 runs when four draws happened to land
  close together. The draw is scripted now: a suite that cries wolf is one nobody
  reads.

### Added
- Tests covering `PlutoSink` against a fake board: that it identifies the firmware,
  passes the profile through instead of defaulting to auto, warns once rather than
  per retry, and refuses an out-of-range rate before writing anything. Four separate
  mutations of that code used to pass the whole suite.

---

## 0.2.0 — 2026-08-10

Everything between the first working version and today. There were no releases in
between, so this is one entry rather than invented history.

### Added
- **Colour video.** `color_bars` / `color_bars100` with a 4.43 MHz subcarrier
  (PAL) / 3.58 MHz (NTSC), burst and U/V chroma, including PAL's line-by-line V
  phase alternation. This is what a detector matching on the modulation profile
  actually recognises — a narrow B/W signal gives a high RSSI and is not seen.
- **PAL50 / NTSC60** progressive standards, 50/60 Hz fields. The old `PAL`/`NTSC`
  names map onto them. The field rate is what removes the vertical roll on the
  detector's monitor.
- **SoapySDR backend** — HackRF, LimeSDR, BladeRF, USRP and others, with the
  power slider mapped onto each device's own gain range.
- **Firmware profiles** (`auto` / `adi` / `tezuka`): which ways of setting the
  sample rate may be tried. `auto` asks the board and falls back, and is right for
  every board tested.
- **Support for boards whose IIO device names differ** (Tezuka builds, PlutoSky,
  custom FPGA images) — the control and DMA devices are found by shape rather than
  by the names pyadi hard-codes. An image with no transmit path is now named as
  such instead of failing with `argument of type 'NoneType' is not iterable`.
- **The window reopens where it was left** — every setting is saved on close and
  on Start, and restored next launch.
- **Bilingual interface**, English and Ukrainian, in the GUI and the CLI.
- **One-click Windows launchers** (`setup.bat`, `run_gui.bat`) and a GUI-first
  README; MIT licence.

### Changed
- **Two-drone spacing is now 18 MHz** (±9). Below ~14 MHz the carriers merge and
  the detector reports one target instead of two.
- **An out-of-range sample rate is refused, not clamped.** The buffer is generated
  for the rate that was asked for and the 15.625 kHz line rate scales with it, so a
  substituted rate would radiate a carrier that looks correct on a spectrum
  analyser and that the detector cannot see.
- **Power defaults are lower.** On 1.2 GHz, −30 dB measured better than −10 dB:
  the compressed PA puts video on its harmonics and the detector can lock onto one
  of those while the fundamental shows a black screen.
- Channel names are qualified as `BAND:CHANNEL`. Seven bare `C1`…`C7` names existed
  in four bands, and a sweep could transmit on 3440 MHz while reporting 1200.

### Fixed
- **A transmitter that reported success and stayed silent.** `tx()` returns without
  error while the DMA never starts. The buffer is now verified through digital
  loopback, and a stale context is dropped and reopened before retrying.
- **A device that rejects a setting now says which one**, and quotes the range it
  publishes, instead of one `[Errno 22] Invalid argument` for four different causes.
- A Tezuka build refusing pyadi's interpolating FIR filter at 20 MSPS — the rate is
  set with the filter off instead, and the difference is stated.
- `probe` reports the real traceback rather than a bare "not found", and opens the
  device the same way the transmitter does, so it cannot succeed where `tx` fails.

---

## 0.1.0 — 2026-07-25

First working version: composite video, FM modulation, cyclic buffer on the Pluto,
band/channel tables, the scenario engine (static, sweep with pause, power ramp,
multi-drone), the CLI and the PySide6 GUI.
