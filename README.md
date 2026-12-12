# digitakt-to-syntakt

Move patterns from an Elektron **Digitakt** to an Elektron **Syntakt**.

Elektron offers no conversion between the two: project files are tied to the
model, and Transfer only moves data within one kind of device. Both machines
can, however, send and receive single patterns as MIDI SysEx. This project
reverse-engineered enough of both (undocumented) pattern formats to read a
Digitakt pattern, write its sequencer data into a Syntakt pattern, and send the
result to the device.

Works on pattern dumps from **Digitakt OS 1.52A** (the original Digitakt, not
Digitakt II) and **Syntakt OS 1.40A**. Other OS versions are untested.

> Not affiliated with, endorsed by, or supported by Elektron Music Machines.
> "Elektron", "Digitakt" and "Syntakt" are trademarks of their owner. The
> formats described here were worked out from dumps made on the author's own
> devices. Use at your own risk and back up first.

## What carries over

| | |
|---|---|
| Trigs | all 64 steps of the 8 audio tracks → Syntakt tracks 1–8 |
| Notes and velocity | per-step overrides |
| Microtiming | per step, −23…+23 |
| Trig conditions | translated through a measured table — the two machines number them differently |
| Parameter locks | FLTR page 1, the shared part of FLTR page 2 (DELAY, BASE, WIDTH), AMP (ATK, HOLD, DEC, delay send, reverb send, PAN, VOL), LFO1, LFO2 — parameter ids translated through a measured table |
| Delay | all 8 parameters |
| Reverb | all 7 shared parameters |
| Base page values | FLTR, AMP, LFO1, LFO2 of each track, plus the track's default NOTE / VEL / LEN / PROB |
| Pattern name and tempo | |

## What does not

| | Why |
|---|---|
| Samples and the SRC page (base values and locks) | Digitakt plays samples, Syntakt plays synth machines. The pattern will play with the machines of the *donor* pattern (see below). |
| Pattern length, track lengths, scale | The fields are located but not written. The result keeps the donor's length — set it on the Syntakt, or use a donor that already has the length you need. |
| Retrig | The flag and rate field are identified; not written. The converter lists the affected steps. |
| Per-step note length | Off by default; `--copy-length` copies it. |
| Filter TYPE, LFO DEST (base values and locks) | The value is an index into a list, and the lists differ between the machines. `--carry-lfo-dest` copies them anyway. |
| AMP OVERDRIVE, filter SRR and PRE/POST, reverb PRE/POST COMP | Digitakt-only parameters. |
| Digitakt MIDI tracks (9–16) | Not handled. |
| Syntakt tracks 9–12 and the FX track | No Digitakt source. The sequencer of tracks 9–12 is cleared (`--keep-unmapped` keeps the donor's); the FX track is never touched. |
| Three step flag bits (`0x4000`, `0x2000`, `0x0400`) | Meaning unknown. |

Every lock or condition that is dropped is reported by the converter, with
track, parameter and reason. Nothing is silently mapped onto a parameter it was
not measured to match.

## How it works

**The donor approach.** A Syntakt pattern contains far more than a sequence:
machine choices, synth pages, a kit, an FX track. None of that exists on a
Digitakt, and building it from nothing would mean understanding every byte. So
the converter starts from a real Syntakt pattern dump — the *donor* — and
replaces only the parts listed above. Everything else stays exactly as the
Syntakt wrote it. You choose the donor: dump a pattern whose 12 tracks already
have the machines you want the Digitakt material to play.

**Why it is possible at all.** The two formats turned out to be siblings:

- the same SysEx framing and 7-bit packing;
- the same 900-byte track body — trigs, notes, velocities, lengths,
  microtiming, conditions at identical offsets;
- the same parameter-lock container (80 records of parameter id + track +
  64 values).

What differs is where things sit (block spacing, name, tempo, effect block),
how trig conditions are numbered, and which id each parameter has. Those
differences were measured with *calibration dumps*: on each machine, patterns
that differ from an empty one by a single known change — for example every
encoder of one page locked to 10, 20, 30 … 80 in order, so that the value
stored in the dump names the encoder it came from.

- [docs/FORMAT.md](docs/FORMAT.md) — the format reference: framing, codec,
  pattern layout for both machines, lock ids, condition table, effect block.
- [docs/CALIBRATION.md](docs/CALIBRATION.md) — how each field was found, what
  every dump in [calibration/](calibration/) contains, and the traps met on the
  way (including why large SysEx dumps arrive corrupted on Windows).

## Requirements

- Python 3.9 or newer. The converter itself uses the standard library only.
- To send to the device from this toolkit: `pip install -r requirements.txt`
  (`mido`, `python-rtmidi`).
- To receive dumps on Windows: Windows PowerShell — `recv_winmm.ps1` talks to
  the Windows MIDI API directly and needs nothing installed.
- A USB (or MIDI) connection to both machines.

Commands below use `python`; on Windows with the launcher use `py`.

## Try it without hardware

The repository includes an untouched Syntakt pattern to act as donor and the
calibration dumps of both machines.

```
git clone https://github.com/karlinextra/digitakt-to-syntakt.git
cd digitakt-to-syntakt

python -m unittest discover -s tests

python inject.py --dt calibration/digitakt/dt3_01.syx --donor examples/syntakt_donor_init.syx --slot B01 --target A01 --out out/A01.syx
python validate.py out/A01.syx
python diffcheck.py examples/syntakt_donor_init.syx out/A01.syx
```

`dt3_01.syx` slot B01 is a Digitakt pattern with sixteen trigs, each carrying
a different trig condition. The tests convert the Digitakt calibration
patterns and check the result against what a Syntakt itself stored when the
same settings were dialled in on it.

## Moving a pattern, step by step

### 0. Back up

Back up the Syntakt project with Elektron Transfer first. Sending a pattern
**overwrites the target pattern slot**. Send only to slots you do not need.

### 1. Connect

On both machines: `SETTINGS → SYSTEM → USB CONFIG` set to **USB MIDI** (not
Overbridge), and under `SETTINGS → MIDI CONFIG → PORT CONFIG` USB enabled for
input and output. Close anything that may hold the MIDI port (a DAW, MIDI-OX,
Overbridge Engine) — on Windows a port can be open in one program only.

### 2. Dump the Digitakt patterns

Start the capture, then on the Digitakt: `SETTINGS → SYSEX DUMP → SYSEX SEND`,
choose the pattern (or the whole project), confirm with YES.

```
powershell -ExecutionPolicy Bypass -File recv_winmm.ps1 -Out dumps\digitakt.syx -PortMatch Digitakt
```

The script waits for data, stops after 8 seconds of silence and validates what
arrived (checksums, lengths, no impossible bytes). `-Count 5` captures five
dumps in a row. A Digitakt sends slowly: about ten seconds per pattern.

Not on Windows: any SysEx librarian that can record a ~32 KB message will do
(untested by the author — see Limitations). Run `python validate.py` on the
file; it tells you whether the capture is intact.

### 3. Get a donor from the Syntakt

On the Syntakt, pick or make a pattern whose tracks 1–8 have the machines you
want, set the AMP pages to the AHD envelope (that is what the Digitakt's AMP
values mean), and dump that single pattern:

```
powershell -ExecutionPolicy Bypass -File recv_winmm.ps1 -Out dumps\donor.syx -PortMatch Syntakt
```

Dump **one pattern, not the project**. Or start with the included
`examples/syntakt_donor_init.syx` — pattern A01 of a new, untouched Syntakt
project.

### 4. Look at what you have (optional)

```
python extract.py dumps/digitakt.syx out/info
```

writes a step grid per track (`report.txt`), everything as JSON, and a `.mid`
per pattern.

### 5. Convert

One pattern, Digitakt slot A05 into Syntakt slot A01:

```
python inject.py --dt dumps/digitakt.syx --donor dumps/donor.syx --slot A05 --target A01 --out out/A01.syx
```

Several, packed from the target slot onwards, or every non-empty pattern into
the slot it had on the Digitakt:

```
python inject.py --dt dumps/digitakt.syx --donor dumps/donor.syx --batch A05,A09,B01 --target A01 --outdir out
python inject.py --dt dumps/digitakt.syx --donor dumps/donor.syx --batch all --same-slot --outdir out
```

Read the output: it lists what was carried and every lock that was dropped,
with the reason. Useful switches: `--track-offset N` (Digitakt track 1 →
Syntakt track 1+N), `--keep-unmapped`, `--no-plocks`, `--no-delay`,
`--no-sound-params` (leave the donor's FLTR / AMP / LFO values alone),
`--no-conditions`, `--copy-length`. `python inject.py -h` lists all of them.

The converter parses its own output back and compares trig counts. To see
exactly which bytes of the donor were changed, and that none of them lies
outside the intended regions:

```
python diffcheck.py dumps/donor.syx out/A01.syx
```

### 6. Send to the Syntakt

```
python send.py --file out/A01.syx          # dry run: shows device, slot, size
python send.py --file out/A01.syx --yes    # sends
python send.py --dir out --yes             # every .syx in the folder
```

Nothing is transmitted without `--yes`, and a damaged file is refused. Open a
project on the Syntakt where the target slots are free; the pattern appears in
the slot given by `--target`. Then set the pattern length on the device if the
donor's does not fit, and save the project.

### 7. Check what the device stored (optional)

Dump the slot back (`SYSEX DUMP → SYSEX SEND` on the Syntakt, captured as in
step 3) and compare:

```
python roundtrip.py out/A01.syx dumps/A01_back.syx
```

Every differing byte is named by the structure it belongs to.

## How it was verified on hardware

A pattern with 139 trigs on four tracks was converted from a Digitakt project
dump, sent to a Syntakt, dumped back from the device and compared with what
was sent:

```
1 of 31744 bytes differ
trigs per track:  T1 18/18   T2 25/25   T3 64/64   T8 32/32   FX 16/16
```

The Syntakt kept every trig, note, velocity, the name and the tempo byte for
byte. The one differing byte (offset `0x067D4`, sent `0x00`, returned `0x4D`)
lies in the sound block of track 12 — donor data the converter does not
touch, which the device filled in itself.

That round trip was made with the first working build, which carried trigs,
notes, velocity, name and tempo. What was added afterwards — conditions,
parameter locks, delay, reverb, base page values — rests on the calibration
pairs: the same settings dialled in on both machines, dumped, and compared.
The tests in this repository replay exactly that: converted Digitakt
calibration patterns must match what the Syntakt stored. No byte-for-byte
round trip through the device is on record for those later features.

Other evidence the layout is right, from a 128-pattern Digitakt project: the
tempo field gives a whole BPM for all 128 patterns and matched the device
display on the five that were checked; every microtiming value falls in
−23…+23; checksum and length verify on 129 of 129 messages.

## Limitations

- **OS versions.** Measured on Digitakt 1.52A and Syntakt 1.40A only. A
  different OS may move fields or renumber parameters. The Syntakt has already
  done so once: its trig-condition list was extended, which is why the two
  machines number conditions differently. Digitakt II is a different format
  and is not supported.
- **Sound.** Only the sequencer and the shared pages move. A converted pattern
  plays the donor's machines, shaped by the Digitakt's filter, amp and LFO
  settings.
- **Length and scale** come from the donor (see above).
- **Trig conditions beyond the measured sixteen** (Digitakt codes above 36)
  are translated by continuing the measured pattern, and the converter says so
  when it does.
- **Receiving dumps** is implemented for Windows only. Large dumps are fragile
  in general: a whole-project Syntakt dump captured with a stock tool arrived
  with 666 corrupted bytes (docs/CALIBRATION.md explains why). Dump single
  patterns, and always run `validate.py`.
- **Sending** from macOS or Linux should work through `mido`, but has only
  been run on Windows.
- Only Digitakt → Syntakt. The format knowledge would serve the opposite
  direction, but nothing here writes Digitakt patterns.

## Files

| | |
|---|---|
| `elektron.py` | the format library: codec, SysEx framing, pattern model, all measured tables |
| `inject.py` | the converter |
| `extract.py` | Digitakt dump → JSON, text report, MIDI files |
| `validate.py` | check a captured dump and say what is in it |
| `diffcheck.py` | donor against converted pattern: were only intended bytes changed |
| `send.py` | send `.syx` to the device |
| `recv_winmm.ps1` | capture dumps on Windows |
| `roundtrip.py` | sent pattern against the same pattern dumped back |
| `caldiff.py` | diff a calibration series against its baseline, labelled by structure |
| `calibration/` | the calibration dumps of both machines |
| `examples/syntakt_donor_init.syx` | an untouched Syntakt pattern, usable as donor |
| `tests/` | self-checks that need no hardware |

## Related projects

- [elk-herd](https://github.com/mzero/elk-herd) — manages Digitakt (and other
  Elektron) projects in the browser; no Syntakt.
- [Elektroid](https://github.com/dagargo/elektroid) — transfer tool for
  Elektron devices, including raw SysEx.
- [libdigitone](https://github.com/d-huck/libdigitone) — Digitone patch
  parsing.

## License

MIT — see [LICENSE](LICENSE).
