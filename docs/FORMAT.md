# Pattern format: Digitakt and Syntakt

What is known about the SysEx pattern dumps of Digitakt (OS 1.52A) and Syntakt
(OS 1.40A). Everything here was read out of dumps; nothing comes from Elektron
documentation, because there is none. Statements are marked **measured** when a
calibration dump isolates them (see [CALIBRATION.md](CALIBRATION.md)) and
**unknown** when they are not understood. The code equivalent of this document
is `elektron.py`.

All multi-byte values are big-endian. Offsets are into the *decoded* pattern
(after 7-bit unpacking) unless stated otherwise.

## 1. SysEx message

```
F0 00 20 3C <dev> 00 <cmd> 01 01 <index>     10-byte header
<payload>                                     7-bit packed, see below
<checksum>   2 x 7-bit, high first  = sum(payload bytes) & 0x3FFF
<length>     2 x 7-bit, high first  = (len(payload) + 5) & 0x3FFF
F7
```

| | Digitakt | Syntakt |
|---|---|---|
| `dev` | `0x0A` | `0x16` |
| `cmd`, pattern | `0x50` | `0x50` |
| `cmd`, project settings | `0x54` (decodes to 2 560 bytes) | not examined |
| pattern message on the wire | 31 613 bytes | 36 294 bytes |
| pattern after decoding | 27 648 = `0x6C00` | 31 744 = `0x7C00` |

`index` is the pattern slot, 0–127: bank × 16 + number − 1 (A01 = 0, H16 = 127).
The receiving device stores the pattern in that slot.

The checksum and length formulas are the same on both machines; they verify on
129 of 129 messages of a Digitakt project dump and on every Syntakt pattern
dump in this repository. A project dump is simply all 128 pattern messages
followed by one settings message.

## 2. 7-bit packing

The payload is packed in groups of eight bytes: the first byte carries the top
bits of the seven that follow. **Bit (6 − k) of the leading byte is the MSB of
data byte k.** A shorter last group is allowed.

A trap worth knowing: with the bit order reversed (`k` instead of `6 − k`),
ASCII strings still decode correctly, because their top bits are zero. The
mistake only shows on bytes ≥ `0x80` — about 4 % of the data. Test a codec on
those. With the right order the `BE EF BA CE` markers appear intact and the
tempo field becomes a plain 16-bit number.

## 3. Pattern layout

```
                                         Digitakt        Syntakt
track blocks                             0x0000          0x0000
  number of blocks                       16              13
  spacing                                911             983
  end of the array                       0x38E5          0x3198
parameter locks (80 x 130 bytes)         0x38F4          0x31EF
pattern name, 18 bytes, NUL padded       0x6194          0x5A8F
tempo, u16, BPM = raw / 120              0x61A6          0x5AA1
"length per track" flag / SCALE MODE     0x61AD          0x5AA8
pattern index (same as header index)     0x61B0          0x5AAB
kit name + 12 track levels               -               0x5C04
sound blocks: first / size / count       0x6224/160/8    0x5C2E/263/12
send effects, u16 each                   0x672A          0x68A8
```

Block counts match the hardware. Digitakt: 8 audio tracks (blocks 0–7) and 8
MIDI tracks (8–15). Syntakt: 12 tracks (blocks 0–11) and the FX track (block
12). Block *i* is track *i* + 1 — **measured** on the device: a first attempt
with a different offset put every track in the wrong place.

The pattern opens with a 4-byte header (Digitakt: `02 64 05 00`). Then, per
track, come 896 bytes of **step arrays** and a **track settings** block of 15
bytes on Digitakt, 87 on Syntakt. The arithmetic closes exactly on both:
4 + 16 × (896 + 15) = `0x38F4` and 4 + 13 × (896 + 87) = `0x31EF`, where the
lock area begins. In the offsets below, the arrays of track *t* are given
relative to *t* × spacing (so the first array sits at +4), and its settings
start at 900 + *t* × spacing.

The format is deterministic: two untouched Digitakt patterns differ in exactly
one byte, the index. That is what makes differential calibration work — one
change on the device, one small diff.

### 3.1 Step arrays — identical on both machines

```
+0x004  128   STEP      64 x u16: trig and flags
+0x084   64   NOTE      0xFF = track default
+0x0C4   64   VELOCITY  0xFF = track default
+0x104   64   LENGTH    note length, 0xFF = track default, 0x7F = INF
+0x144   64   MICRO     microtiming, signed, 0 = on the grid, -23..+23
+0x184   64   CONDITION trig condition code, 0xFF = none
+0x1C4   64   retrig, other   default 46 (DT) / 14 (ST); purpose unknown
+0x204   64   retrig RATE     default 9 (DT) / 12 (ST)
+0x244   64   always 0
+0x284  256   0xFF
```

128 + 8 × 64 + 256 = 896. The offsets are the same on Digitakt and
Syntakt, which is why moving sequencer data is nearly mechanical.

**STEP word.** Bit `0x0010` is not data: it is set in every odd step slot and
clear in every even one (checked on 131 072 steps). With it masked off:

| Digitakt | Syntakt | |
|---|---|---|
| `0x0000` | `0x0000` | empty step |
| `0x0280` | `0x0380` | trig |
| `0x0281` | `0x0381` | trig; bit `0x0001` unknown, preserved by the converter |
| `0x8000` set | `0x8000` set | **retrig on** (measured on both) |
| `0x4000`, `0x2000`, `0x0400` | | unknown; seen together on a Syntakt step with note, velocity, length and condition all set. Setting a note or a velocity alone does not raise them (measured on Digitakt). |

The base differs by one bit, `0x0100`. The converter rebases a Digitakt trig
onto `0x0380`, keeps bit `0x0001`, and reports steps that carry higher flags
without copying those flags.

**NOTE, VELOCITY.** Plain MIDI-style numbers; **measured**: note +1 semitone
stores 61, velocity 1 stores 1.

**LENGTH.** **Measured** on both machines: INF stores `0x7F`.

**MICRO.** Read as a signed byte, every value in a 128-pattern project falls
in −23…+23 — exactly the range the devices offer.

**CONDITION** is an enumeration, and **the machines number it differently**:
`1:2` is 30 on Digitakt and 32 on Syntakt. The Syntakt list was extended in a
later OS and the insertions shifted the numbering. Measured by putting sixteen
trigs on one track, each with the next condition from the device's own list,
on both machines:

```
Digitakt  21  22  23  24  25  26  27  28  29  30  31  32  33  34  35  36
Syntakt   21  22  23  24  25  26  27  28  29  32  33  34  36  38  40  42
```

Beyond 36 (a real project contained 37 and 38) the converter continues the
step of two that holds over the last four measured points, and says that it
is extrapolating. Codes below 21 are not mapped. Which condition each code
names was not recorded — only the pairing.

**Retrig.** Bit `0x8000` of the step word switches it on; the array at
`+0x204` is its RATE (**measured**: changing RATE moved 9 → 16). On steps
without the bit both retrig arrays always hold their defaults.

### 3.2 Track settings

15 bytes on Digitakt, 87 on Syntakt, right after the track's arrays.

| | Digitakt offset | Syntakt offset |
|---|---|---|
| default NOTE | 0 | 64 |
| default VEL | 1 | 65 |
| default LEN | 2 | 66 |
| track length in steps | 9 | 74 |
| PROB | 12 | 77 |

**Measured**: setting the same base values on both machines moved these bytes
through the same transitions (60→62, 100→20, 14→92, 100→40). Changing the
*pattern* length changes the length byte of every track; changing one
track's length changes only that track's byte and raises the per-track flag
(`0x61AD` on Digitakt, `0x5AA8` SCALE MODE on Syntakt).

### 3.3 Parameter locks

The same container on both machines, 80 records of 130 bytes:

```
[parameter id: 1][track: 1][64 x u16 value]
```

`0xFFFF` = no lock on that step; a record with id `0xFF` and track `0xFF` is
free. The value sits in the high byte (the low byte carries a fraction). On
Syntakt, track `0x0C` is the FX track: its automation lives in the same area.

The container is identical but **the ids are not**. All ids below are
**measured** with every encoder of a page locked to 10, 20, 30 … in encoder
order, so the stored value names the encoder.

| Page | Parameter | Digitakt id | Syntakt id |
|---|---|---|---|
| FLTR | ATK, DEC, SUS, REL | `1D` `1E` `1F` `20` | `20` `21` `22` `23` |
| FLTR | FREQ, RESO, TYPE, ENV | `1A` `1B` `1C` `19` | `1C` `1D` `1E` `1B` |
| FLTR 2 | DELAY | `23` | `1F` |
| FLTR 2 | BASE, WIDTH | `21` `22` | `24` `25` |
| FLTR 2 | SRR, PRE/POST (Digitakt only) | `24` `2D` | — |
| FLTR 2 | FENV (Syntakt only) | — | `35` |
| AMP | ATK, HOLD, DEC | `25` `26` `27` | `27` `28` `29` |
| AMP | OVERDRIVE (Digitakt only) | `28` | — |
| AMP | delay send, reverb send, PAN, VOL | `29` `2A` `2B` `2C` | `2C` `2D` `2E` `2F` |
| AMP | SUS, REL (Syntakt, ADSR mode only) | — | `2A` `2B` |
| AMP | AHD/ADSR switch (Syntakt; 0 = AHD) | — | `31` |
| LFO1 | eight encoders | `01 03 05 07 09 0B 0D 0F` | same |
| LFO2 | eight encoders | `02 04 06 08 0A 0C 0E 10` | same |
| SRC | (Digitakt) | `11`…`17` | — |
| TRIG (probably) | Syntakt: two lanes appeared when the first page was locked, while note, velocity, length and condition went to the step arrays | — | `33` `34` |

Things that are easy to get wrong:

- On the Digitakt FLTR page the encoder order is not the id order: encoders
  1–4 are `1D`–`20` and 5–8 wrap back to `1A`, `1B`, `1C`, `19`.
- The shift between the machines is not uniform (+3 for some parameters, +2
  for others, 0 for the LFOs). An early attempt that lined up id ranges gave a
  uniform "+2" rule; it was wrong.
- Pairing by locked value alone is wrong on the AMP page. Digitakt has one
  encoder more (OVERDRIVE), so "40" is OVERDRIVE on Digitakt and delay send on
  Syntakt. The page layouts have to be taken into account.
- Id `24` exists on both machines and means different things (SRR on Digitakt,
  BASE on Syntakt).
- PAN is bipolar with an offset of 64 (+63 is stored as 127) on both machines;
  no conversion is needed.
- Filter TYPE and LFO DEST (the fourth LFO encoder; ids `07` and `08`) pair up
  by id, but their values index lists that differ between the machines. The
  position of DEST is taken from the standard Elektron LFO page layout rather
  than from a dedicated dump.

In a 128-pattern Digitakt project, 57 patterns used locks: 2 769 locked steps
over 22 different parameter ids.

### 3.4 Sound blocks — base parameter values

One block per track, 160 bytes on Digitakt and 263 on Syntakt:

```
+0x00  BE EF BA CE 00 00 00 <type>      type 0x02 (Digitakt) / 0x07 (Syntakt)
+0x08  00 00 00 00
+0x0C  sound name, 16 bytes
+0x1E  flat array of u16, value in the high byte
```

Slot numbers in that array, **measured** by setting base values 10, 20, 30 …
on track 1 and diffing against an untouched pattern:

| Parameter | Digitakt slot | Syntakt slot |
|---|---|---|
| LFO1 / LFO2, eight each | 0–15, interleaved (LFO1 even, LFO2 odd) | same |
| FLTR ENV, FREQ, RESO, TYPE | 24, 25, 26, 27 | 26, 27, 28, 29 |
| FLTR ATK, DEC, SUS, REL | 28, 29, 30, 31 | 31, 32, 33, 34 |
| FLTR DELAY | 34 | 30 |
| FLTR BASE, WIDTH | 32, 33 | 35, 36 |
| FLTR SRR, PRE/POST | 35, 44 | — |
| AMP ATK, HOLD, DEC | 36, 37, 38 | 38, 39, 40 |
| AMP OVERDRIVE | 39 | — |
| AMP delay send, reverb send, PAN, VOL | 40, 41, 42, 43 | 43, 44, 45, 46 |

LFO DEST is slot 6 (LFO1) and 7 (LFO2). The remaining slots — the SRC page on
Digitakt, the machine and SYN page on Syntakt — are not mapped; there is
nothing to pair them with.

### 3.5 Send effects

Delay and reverb are stored **in the pattern**, not in the project settings:
across a 128-pattern Digitakt project each slot takes 13–19 different values.
The block is an array of u16 with the value in the high byte.

| Slot | Digitakt | Syntakt |
|---|---|---|
| 0–7 | delay, defaults 23, 0, 64, 32, 32, 96, 0, 110 | delay, the same eight defaults |
| 8 | reverb PRE (default 8) | unused (1) |
| 9–14 | reverb DEC, FREQ, GAIN, HPF, LPF, VOL | reverb PRE, DEC, FREQ, GAIN, HPF, LPF |
| 15 | reverb PRE/POST COMP | reverb VOL |
| 16–17 | 32, 24 (never seen to change) | 1, 0 (never seen to change) |

The Digitakt offset was found by searching for the delay's default signature
taken from the Syntakt; it turned up at the same address in 86 of 128
patterns. Eight identical defaults in the same order are the evidence that the
delay maps slot for slot.

Reverb: Digitakt slot N → Syntakt slot N + 1 for N = 8…14; PRE/POST COMP has
no counterpart. Note that Digitakt stores VOL before the COMP switch although
the encoders are in the other order. **Measured** with 10, 20, 30 … on both
machines; all seven agree, including one parameter that settled on 19 from a
dialled 20 on both.

## 4. Things looked at and left alone

**Transfer project files (`.dtprj`, `.stprj`).** A ZIP holding a plain
`manifest.json` (product type, OS version, sample list) and a binary blob:
magic `AC 11 D3 03`, an ASCII build string, sections marked `BE EF BA CE`, a
trailer with a 4-byte checksum, a 4-byte length (blob size − 43) and the magic
`AA A1 DA AA`. The contents are packed with a variable-length scheme that is
not deflate, PackBits, LZ4 or zero-RLE, and the checksum matched none of nine
common algorithms tried. The SysEx route needs none of this.

**Unknowns.** Step flag bits `0x4000`, `0x2000`, `0x0400`; the second retrig
array; the pattern header; most of the track settings block; the Syntakt kit
area; the Digitakt settings message (`cmd 0x54`); everything about the
Digitakt MIDI tracks beyond "same block shape".
