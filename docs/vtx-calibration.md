# The emulator against a recorded VTX

[Українською](vtx-calibration.uk.md)

How the emulator's signal compares with recordings of a real analog FPV transmitter. No
default was changed because of this; the settings at the end are for you to choose.

**In short:** the recorded transmitter swings about **5.0 MHz** from sync tip to white. The
emulator's defaults are 6 MHz (command line) and 7 MHz (GUI, shipped scenarios), so its sync
pulses are 25–45 % deeper and its spectrum is wider. With `--deviation 5.04e6` sync depth and
spectrum agree with the recording.

## What was measured

The recordings are from
[shramko-analog-fpv-link](https://github.com/AndriiShramko/shramko-analog-fpv-link/tree/main/demod/data)
by Andrii Shramko (CC BY 4.0, commit `5c88f57`): an analog quad's NTSC camera with an OSD,
sent by its 5.8 GHz transmitter and received by the RF chip inside DJI goggles.

| Recording | Rate | Length | Used |
|---|---|---|---|
| `s8_1`, `s8_6` | 15.36 MSPS, filtered to about ±5 MHz | 10.9 ms each | yes |
| `b5_0c`, lane 1 | 30.72 MSPS, about ±10 MHz | 5.5 ms | yes, also for the spectrum |
| `t_a0c`, lane 1 | 15.36 MSPS | 10.7 ms | sync depth and OSD only: it has FM clicks |
| `s4_3`, lane 0 of `t_a0c` and `b5_0c` | | | no: an overloaded receive chain distorts the frequency scale |

**This is one transmitter, one camera and one receiver.** Another VTX may differ.

Method: the phase step between samples gives the frequency; a 1.2 MHz low-pass removes the
color; the levels are averages over 1.3–3.6 µs (sync tip) and 5.9–7.6 µs (back porch) after the
start of each line's sync. The same code run on the emulator's own signal returns the deviation
it was set to within 0.2 %.

## Results

| | Recorded VTX | Emulator |
|---|---|---|
| Sync depth, tip to blanking | **1.44 MHz** (1.440, 1.441, 1.442, 1.447 in the four recordings) | 1.80 MHz at the 6 MHz default, 2.10 MHz at 7 MHz (PAL50) |
| Deviation, tip to white | **5.04 MHz pp**, if the camera's sync has the standard 2/7 of the NTSC swing | 6 or 7 MHz pp |
| OSD characters | about 144 IRE, well above white, so tip to OSD is ~6.6 MHz | nothing goes above 100 IRE |
| Sync pulse at half height | 4.71 µs | 4.69 µs |
| Line period | 63.554–63.555 µs | 63.556 µs |
| Scanning | interlaced 525 lines, with equalizing pulses | `NTSC525`: the same. `NTSC60`, `PAL50`: progressive, without them |
| Color burst, amplitude to sync depth | 0.48–0.58 | 0.50 |
| AC coupling, time constant | 12.6 ms and 13.5 ms in two recordings; the third gives only a lower limit of ~15 ms | off; `--ac-tau-ms 13` |
| Sound subcarrier | none: nothing above 0.004 MHz at 6.0–6.75 MHz, where −27.5 dBc would give ~0.5 MHz | off |
| Pre-emphasis | none: CCIR 405 would make the burst 4.4 times larger against the sync | off |
| Polarity | sync tip at the lowest frequency | the same |

## Shape of the spectrum

![Spectrum of the recording and of the emulator at two deviations](vtx-spectrum.svg)

For a fair comparison the emulator shows the recording's own picture, decoded from it in color,
in `NTSC525` with `--ac-tau-ms 13` and behind a filter as wide as the receiver's. Width that
holds a given share of the power, MHz:

| Picture of | Share | Recorded | Emulator 5.04 MHz | 6 MHz | 7 MHz |
|---|---|---|---|---|---|
| `b5_0c` | 90 % | 3.5 | 4.2 | 5.0 | 5.8 |
| | 99 % | 4.6 | 4.8 | 5.6 | 6.6 |
| `s8_1` | 90 % | 4.7 | 4.7 | 5.6 | 6.5 |
| | 99 % | 6.9 | 5.4 | 6.4 | 7.3 |
| `s8_6` | 90 % | 3.3 | 3.4 | 4.1 | 4.8 |
| | 99 % | 6.6 | 4.6 | 5.4 | 6.3 |

- The peaks of sync tip, blanking and burst fall into place at 5.04 MHz.
- In `s8_1` and `s8_6` the last percent is wider because of a hump about 4 MHz above the center
  of the recording. `b5_0c` does not have it. Where it comes from is not known.
- **The test pattern matters as much as the deviation.** A camera picture has little color:
  99 % of its power fits into 5–7 MHz. `color_bars` needs 8.3 MHz at the same deviation, and
  9.5–10.3 MHz at the defaults. The "~17 MHz occupied bandwidth" the program prints is Carson's
  rule, an upper estimate.

## Known differences that remain

- **OSD above white** is not emulated.
- **High frequencies leave the emulator slightly too strong**, because the modulator adds up
  samples instead of integrating between them: at 20 MSPS +0.5 dB at 3.58 MHz, +0.7 dB at
  4.43 MHz and +1.6 dB at 6.5 MHz. A receiver that takes phase steps at the same sample rate
  does not see it.
- **Pale color** in the default `PAL50` (71 % of nominal) and `NTSC60` (67 %); `PAL625` and
  `NTSC525` are nominal.

## What you could change

To get the recorded transmitter today, without touching any default:

```bash
python -m fpv_emulator.cli gen --standard NTSC525 --deviation 5.04e6 --ac-tau-ms 13 --media flight.mp4 --seconds 2 --out vtx.iq
```

For a PAL camera on the same transmitter the deviation stays 5.04 MHz (the same MHz per volt)
and the sync depth becomes 1.51 MHz.

Open questions, in the order of their effect:

1. **Default deviation, 6 and 7 MHz → 5 MHz?** It is closer to this transmitter. Against it:
   the present profile is the one that was checked on a real detector, and one VTX is a small
   sample. Try 5 MHz on the detector first.
2. **One default instead of two** for the command line and the GUI.
3. **Nominal color** in `PAL50` and `NTSC60`.

A recording of your own VTX showing a known picture, ideally one with a full white area, would
settle the first question better than these recordings can.
