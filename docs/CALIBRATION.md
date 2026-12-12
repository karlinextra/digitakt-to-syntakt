# How the format was found

The method, the dumps it produced, and the traps on the way. The results are
in [FORMAT.md](FORMAT.md).

## Method

**Differential dumps.** The pattern format is deterministic: two untouched
patterns differ in one byte, their index. So: make one change on the device,
dump the pattern, diff it against an untouched one. Whatever moved is the
field. `caldiff.py` does the diff and labels every changed byte with the
structure it falls in:

```
python caldiff.py calibration/syntakt/cal_01.syx
python caldiff.py calibration/syntakt/cal2_01.syx --baseline 4
python caldiff.py calibration/digitakt/dtbase_01.syx calibration/digitakt/dtbase_02.syx
```

**A whole page per dump.** A parameter-lock record stores the parameter id as
a plain byte. Put one trig on track 1, step 1, hold it and turn all eight
encoders of a page: eight records appear and their ids can be read straight
off. That cut the work from dozens of dumps to a handful.

**Let the value name the encoder.** Lock the encoders to 10, 20, 30 … 80 from
left to right. The value stored in each record then says which encoder made
it, and the two machines can be paired position by position, with no
assumption about how ids are laid out. The first series used arbitrary values;
only the id *ranges* could be lined up, and that produced a tidy rule
("Syntakt id = Digitakt id + 2") which was wrong. The real mapping is not
uniform, and the Digitakt filter page does not even store its encoders in
order.

**Know the page layouts.** Values alone still mislead where the pages differ.
Digitakt's AMP page has eight encoders, Syntakt's (in AHD mode) seven —
OVERDRIVE is missing — so the value 40 is OVERDRIVE on one and delay send on
the other. The parameter names read off both screens settled it.

**Same list position on both machines** for enumerations. Trig conditions:
sixteen trigs on one track, each with the next condition from the device's own
list, on both machines. Step N then carries the same condition on both, and
the codes pair by step number.

**Search for a signature.** The send-effect block was found on Syntakt by
turning the delay and reverb knobs. On Digitakt it was found by searching for
the Syntakt's delay defaults (23, 0, 64, 32, 32, 96, 0, 110); they turned up
at one address in 86 of 128 patterns.

**Check against the music.** Decoded notes of a real project ranged 36–77 with
a peak at 60, velocities 73–127 with a peak at 100, and the step grids read as
drum and melody parts — kick on eighths with fills, hats on every step. That
is stronger than any formal check.

### Rules for taking calibration dumps

- One dump, one pattern. Not the whole project (see "Large dumps" below).
- Each pattern differs from the baseline by one meaningful change; the trig is
  always on track 1, step 1.
- Capture with `recv_winmm.ps1`; it validates what arrived. A damaged
  calibration dump produces a wrong field map without any warning.
- The baseline and the changed patterns come from the same session.
- Digitakt on OS 1.52A, Syntakt on OS 1.40A.

## The dumps in `calibration/`

All patterns are otherwise empty; the slot is the pattern slot inside the
file. "10…80" means the page's encoders set to 10, 20, 30 … in order.

### Syntakt

`cal_01.syx` — arbitrary lock values

| Slot | Change | Result |
|---|---|---|
| A01 | none | baseline |
| A02 | trig, note length INF | length array, INF = `0x7F` |
| A03 | trig condition 1:2 | condition array, 1:2 = `0x20` |
| A04 | retrig on | step bit `0x8000` |
| A05 | pattern length 16 → 32 | length byte in every track's settings (+74). This slot had held a converted pattern before, hence its 84 BPM. |
| A06 | scale per track | `0x5AA8` = SCALE MODE |
| A07 | first page locked | ids `33`, `34`; note, velocity, length and condition went into the step arrays (so probably the TRIG page) |
| A08 | FLTR page locked | ids `1B`–`23` |
| A09 | AMP page locked | ids `27`–`2F` |
| A10 | LFO1 locked | ids `01`–`0F`, odd |

A02…A10 also confirm the in-body pattern index at `0x5AAB`: it reads 1…9.

`cal2_01.syx` — baseline is the last pattern (`--baseline 4`)

| Slot | Change | Result |
|---|---|---|
| A11 | AMP in ADSR mode, locked | ids `27`, `29`, `2A`, `31`; `31` is the AHD/ADSR switch |
| A12 | second filter page locked | ids `1F`, `24`, `25`, `35` |
| A13 | LFO2 locked | ids `02`–`10`, even |
| A14 | delay and reverb turned | the send-effect block at `0x68A8`; no locks |
| A15 | none | baseline |

`st3_01.syx`, `st_amp_ahd_01.syx`, `st_fltr2_01.syx` — disciplined values;
baseline is A15 above

| Slot | Change | Result |
|---|---|---|
| B01 | FLTR locked 10…80 | measured FLTR pairs; `1F` is *not* on the first page |
| B02 | AMP in ADSR mode locked 10…80 | `2A`, `2B` = SUS, REL |
| B03 | 16 trigs, 16 conditions | Syntakt half of the condition table |
| B04 | reverb 10…80 | encoder N → slot 8 + N |
| B05 | track 1 length 32 | per-track length (+74) and the SCALE MODE flag |
| B06 | AMP in AHD mode locked 10…70 | the whole AMP page: seven encoders, `27 28 29 2C 2D 2E 2F` |
| B07 | second filter page locked 10…40 | DELAY `1F`, FENV `35`, BASE `24`, WIDTH `25` |

`stbase_01.syx` — **base** values (encoders turned without holding a trig),
track 1, a new project

| Slot | Change |
|---|---|
| A01 | none — baseline. This pattern is also `examples/syntakt_donor_init.syx`. |
| A02 | TRIG page 10…80 |
| A03 | FLTR page 1, 10…80 |
| A04 | FLTR page 2, 10…40 |
| A05 | AMP (AHD), 10…70 |
| A06 | LFO1 |
| A07 | LFO2 |

### Digitakt

`dtcal_01.syx` — arbitrary lock values

| Slot | Change | Result |
|---|---|---|
| A01 | none | baseline for all Digitakt lock series |
| A02 | SRC page locked | ids `11`–`17` |
| A03 | FLTR page locked | ids `19`–`20` |
| A04 | AMP page locked | ids `25`–`2C` |
| A05 | LFO1 locked | ids `01`–`0F`, odd |

`dt2_01.syx` — disciplined values

| Slot | Change | Result |
|---|---|---|
| A06 | FLTR locked 10…80 | encoder order ≠ id order: 10–40 landed on `1D`–`20`, 50, 60 on `1A`, `1B` |
| A07 | AMP locked 10…80 | encoder order = id order, `25`–`2C` |
| A08 | delay and reverb turned | the send-effect block at `0x672A` |
| A09 | LFO2 locked | ids `02`–`10`, even — Digitakt has two LFOs with the same ids as Syntakt |
| A10 | second filter page locked | DELAY `23`, SRR `24`, BASE `21`, WIDTH `22`, PRE/POST `2D` |
| A11 | note +1 semitone | note = 61; no step flag raised |
| A12 | velocity 1 | velocity = 1; no step flag raised |
| A13 | note length INF | `0x7F`, as on Syntakt |
| A14 | trig condition 1:2 | `0x1E` — against `0x20` on Syntakt |
| A15 | retrig on, RATE changed | step bit `0x8000`; RATE array 9 → 16 |
| A16 | track 1 length 32 | per-track length (+9 in the track settings); flag at `0x61AD` |

`dt3_01.syx`

| Slot | Change | Result |
|---|---|---|
| B01 | 16 trigs, the same 16 conditions as Syntakt B03 | the condition table |
| B02 | reverb 10…80 | reverb pairs |

`dtbase_01.syx`, `dtbase_02.syx` — base values, track 1

| Slot | Change |
|---|---|
| H01 | none — baseline |
| H02 | TRIG page 10…80 |
| H03 | FLTR page 1, 10…80 |
| H04 | FLTR page 2, 10…50 |
| H05 | AMP, 10…80 |
| H06 | LFO1 |
| H07 | LFO2 (`dtbase_02.syx`) |

Not every encoder takes the dialled number — switches and enumerations store
their own codes, and bipolar parameters store an offset value — but enough do
to fix each page.

## Getting dumps in and out

Elektron Transfer does not send or receive raw SysEx, so patterns travel over
a plain MIDI port.

### Large dumps arrive damaged

A whole-project Syntakt dump (4.6 MB) captured with a stock MIDI utility
contained 666 bytes above `0x7F` in 318 places — impossible inside SysEx. The
proof that the transport did it, not the format: each message's own length
field gave the same value as a clean single-pattern dump, while the message
was 58 bytes longer. Bytes had been inserted.

Windows hands a long SysEx to the application in chunks through a pool of
buffers. If the application does not return buffers fast enough, data is lost
or repeated. A common default is 4 buffers of 1 024 bytes, far too little for
megabytes. A single 36 KB pattern usually survives.

Hence: dump one pattern at a time, and check every capture. `validate.py` and
the loader in `elektron.py` reject files with impossible bytes, truncation, or
a bad checksum or length.

### Python MIDI libraries truncate SysEx on Windows

`python-rtmidi` has its SysEx buffer size fixed at compile time (1 024 bytes)
and on the Windows MIDI API delivers only the first chunk: a 36 KB dump
arrives cut at exactly 1 024 bytes. `mido` on top of it then discards the
truncated message without a word, so the first attempts looked like "the
device sends nothing" while data was in fact arriving. Looking at raw bytes
was the only way to see it.

`recv_winmm.ps1` therefore calls `winmm.dll` directly and manages its own
buffer pool (256 buffers of 2 KB by default), handing spent buffers back while
the message is still coming in. It needs no packages.

Sending is not affected; `send.py` uses `mido`.

### A Digitakt sends slowly

About a third of the Syntakt's speed: a 31 KB pattern takes around ten
seconds. A buffer is handed over only when it is full, so with large buffers
and a slow sender the idle detector can cut a capture in the middle of a
message. The defaults (2 KB buffers, 8 s of silence) suit both machines; do
not raise the buffer size for a Digitakt.

### If the port will not open

On Windows a MIDI port belongs to one program at a time. Usual holders: a MIDI
monitor (even minimised to the tray), Overbridge Engine (the device must be in
USB MIDI mode, not Overbridge), a DAW. If the port stays busy after closing
them, unplug and replug the USB cable — a killed process can leave a stuck
handle in the driver.

### Sending

The device stores a received pattern in the slot named in the message header;
`inject.py --target` sets it. Alternatively arm `SYSEX DUMP → SYSEX RECEIVE`
on the device and pick the slot there. The hardware round trip described in
the README was done the first way.

## A fallback that needs no format knowledge

`extract.py` writes a `.mid` per pattern (channels 1–8 = Digitakt tracks 1–8,
tempo included, notes one step long). Played from a DAW into a Syntakt set to
receive notes on those channels, with live recording on, this moves trigs and
notes without touching SysEx at all — but not names, tempo, locks or
conditions. One thing to watch: the Syntakt gives external notes priority over
its sequencer, so a missing note-off sounds like a stuck track.
