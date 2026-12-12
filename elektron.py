"""Elektron SysEx pattern format: Digitakt and Syntakt.

Everything here was read out of real dumps: a 129-message Digitakt project
dump, single Syntakt pattern dumps, and the calibration series in
calibration/. See docs/FORMAT.md for the layout and docs/CALIBRATION.md for
how each field was found.

Message framing
    F0 00 20 3C <dev> 00 <cmd> 01 01 <index>    10-byte header
    <payload>                                    7-bit packed
    <checksum>  2 x 7-bit BE = sum(payload) & 0x3FFF
    <length>    2 x 7-bit BE = (len(payload) + 5) & 0x3FFF
    F7

7-bit packing
    groups of 8: first byte carries the MSBs of the next 7,
    bit (6-k) belongs to data byte k.  Trailing partial group allowed.
"""
from __future__ import annotations
import sys
from dataclasses import dataclass, field

# Pattern names use Elektron's own character set, which goes past ASCII. A
# Windows console or a redirected pipe may not be able to print such a name;
# show a placeholder there rather than die halfway through a batch.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors='replace')
    except (AttributeError, ValueError):
        pass

ELEKTRON_ID = b'\x00\x20\x3c'
CMD_PATTERN = 0x50
CMD_SETTINGS = 0x54

# ---------------------------------------------------------------- 7-bit codec

def dec7(b: bytes) -> bytes:
    out = bytearray()
    for i in range(0, len(b), 8):
        grp = b[i:i + 8]
        msbs = grp[0]
        for k, v in enumerate(grp[1:]):
            out.append(v | (0x80 if msbs & (1 << (6 - k)) else 0))
    return bytes(out)


def enc7(b: bytes) -> bytes:
    out = bytearray()
    for i in range(0, len(b), 7):
        grp = b[i:i + 7]
        msbs = 0
        for k, v in enumerate(grp):
            if v & 0x80:
                msbs |= 1 << (6 - k)
        out.append(msbs)
        out += bytes(v & 0x7F for v in grp)
    return bytes(out)


# ------------------------------------------------------------ message framing

def split_sysex(data: bytes) -> list[bytes]:
    msgs, i = [], 0
    while i < len(data):
        if data[i] != 0xF0:
            raise ValueError(f'expected F0 at offset 0x{i:x}, got 0x{data[i]:02x}')
        j = i + 1
        while j < len(data) and data[j] <= 0x7F:
            j += 1
        if j >= len(data) or data[j] != 0xF7:
            bad = data[j] if j < len(data) else None
            raise ValueError(
                f'message at 0x{i:x} is corrupt: byte 0x{bad:02x} at 0x{j:x} '
                f'(offset {j - i} in message) cannot occur inside SysEx')
        msgs.append(data[i:j + 1])
        i = j + 1
    return msgs


def check_clean(data: bytes) -> list[tuple[int, int]]:
    """Return [(offset, byte)] for every byte that cannot occur in a SysEx stream.
    A non-empty result means the dump was damaged in transit."""
    return [(i, b) for i, b in enumerate(data)
            if b >= 0x80 and b not in (0xF0, 0xF7)]


@dataclass
class Message:
    dev: int
    cmd: int
    index: int
    data: bytes          # decoded, 8-bit
    raw_header: bytes

    @classmethod
    def parse(cls, m: bytes) -> 'Message':
        if m[1:4] != ELEKTRON_ID:
            raise ValueError(f'not an Elektron message: {m[:6].hex(" ")}')
        payload = m[10:-5]
        cs = (m[-5] << 7) | m[-4]
        ln = (m[-3] << 7) | m[-2]
        if cs != sum(payload) & 0x3FFF:
            raise ValueError('checksum mismatch')
        if ln != (len(payload) + 5) & 0x3FFF:
            raise ValueError('length mismatch')
        return cls(dev=m[4], cmd=m[6], index=m[9], data=dec7(payload),
                   raw_header=m[:10])

    def build(self) -> bytes:
        payload = enc7(self.data)
        cs = sum(payload) & 0x3FFF
        ln = (len(payload) + 5) & 0x3FFF
        return (self.raw_header + payload
                + bytes([cs >> 7, cs & 0x7F, ln >> 7, ln & 0x7F, 0xF7]))


# ------------------------------------------------------------- device profiles

BANKS = 'ABCDEFGH'

# offsets inside a 900-byte track body
BODY_LEN = 900
STEP_OFF = 0x004          # 64 x u16 big-endian
STEP_PARITY = 0x0010      # set in odd slots, cleared in even; not a data bit
ARR = {                   # 64 x u8 each
    'note': 0x084,        # 0xFF = use the track default
    'velocity': 0x0C4,    # 0xFF = default
    'length': 0x104,      # note length, 0xFF = default, 0x7F = INF
                          # confirmed: calibration A02 set INF -> 0x7F
    'micro': 0x144,       # microtiming, SIGNED, 0 = on the grid
                          # confirmed: every value in the project is in -23..+23
    'condition': 0x184,   # trig condition, 0xFF = none
                          # confirmed: calibration A03 set 1:2 -> 0x20
    'retrig_other': 0x1C4,  # only meaningful with TRIG_RETRIG; purpose unknown
                            # (LEN or velocity curve). Default 46 (DT) / 14 (ST)
    'retrig_rate': 0x204,   # retrig RATE. Default 9 (DT) / 12 (ST)
                            # confirmed: Digitakt calibration A15 moved it 9 -> 16
    'p8': 0x244,          # always 0
}
SPARSE = ('note', 'velocity', 'length', 'condition')   # 0xFF = no override
STEPS = 64

TRIG_RETRIG = 0x8000      # confirmed: calibration A04 toggled Retrig -> 0x8381

# Trig conditions are an enumeration and the machines number them differently.
# Measured by putting sixteen trigs on one track, each with the next condition
# from the device's own list, and doing the same on both machines: step N then
# carries the same condition on both, so the codes pair by step number.
# The first nine are identical; after that Syntakt has an extra entry for every
# Digitakt one - the negative variants added in a later OS.
CONDITION_MAP = {
    21: 21, 22: 22, 23: 23, 24: 24, 25: 25, 26: 26, 27: 27, 28: 28, 29: 29,
    30: 32, 31: 33, 32: 34, 33: 36, 34: 38, 35: 40, 36: 42,
}
# Beyond the measured range the step of 2 continues cleanly over four points,
# so extrapolation is reasonable - but it is extrapolation, and the injector
# says so when it uses it.
CONDITION_EXTRAPOLATE_FROM = 33


def condition_dt_to_st(v: int) -> tuple[int | None, bool]:
    """Digitakt condition code -> (Syntakt code, measured?)."""
    if v in CONDITION_MAP:
        return CONDITION_MAP[v], True
    if v > max(CONDITION_MAP):
        return CONDITION_MAP[36] + 2 * (v - 36), False
    return None, False
# The 11 (DT) / 83 (ST) bytes between track bodies are the TRAILER of the
# preceding track, not the header of the next one: Digitakt calibration A16 set
# the length of track 1 alone and the byte that moved sits in the block at
# 0x384, which follows body 0.
BLOCK_TRAILER_LENGTH = {0x0A: 9, 0x16: 74}   # per-device offset of track length
DT_PER_TRACK_LENGTH_FLAG = 0x061AD           # confirmed: Digitakt A16

# ------------------------------------------------- base parameter values
#
# These are the "parent" page settings, not p-locks. Two places hold them.
#
# 1. The per-track SETTINGS block. Track N's block sits right after that
#    track's arrays, at 900 + N * stride, and is (4 + stride - 900) bytes:
#    15 on Digitakt, 87 on Syntakt. The arithmetic closes exactly:
#    4 + 16*896 + 15*15 = 14565, the end of the Digitakt track array.
# 2. The SOUND block, as a flat array of u16 (value in the high byte) starting
#    at +0x1E, after the 16-byte sound name.
#
# Everything below was measured the same way as the p-lock table: set the eight
# encoders of a page to 10, 20, 30 ... 80 as BASE values on track 1, dump, diff
# against an untouched pattern. The value then names the encoder.

def settings_off(dev: 'Device', track: int) -> int:
    return 900 + track * dev.stride


def settings_size(dev: 'Device') -> int:
    return 4 + dev.stride - 900


# Per-track sequencer defaults, offsets inside the settings block.
# The value transitions matched on both machines (60->62, 100->20, 14->92,
# 100->40), which pins the pairing down.
SETTINGS_PARAMS = {          # name: (Digitakt offset, Syntakt offset)
    'NOTE':  (0, 64),
    'VEL':   (1, 65),
    'LEN':   (2, 66),
    'PROB':  (12, 77),
}
TRACK_LENGTH_OFF = {0x0A: 9, 0x16: 74}      # inside the settings block

# Sound-block u16 slot numbers, counted from +0x1E.
# None on the Syntakt side means the machine has no such parameter.
SOUND_PARAMS = {             # name: (Digitakt slot, Syntakt slot)
    # FLTR page 1 - same eight encoders on both machines
    'FLTR ATK':  (28, 31),
    'FLTR DEC':  (29, 32),
    'FLTR SUS':  (30, 33),
    'FLTR REL':  (31, 34),
    'FLTR FREQ': (25, 27),
    'FLTR RESO': (26, 28),
    'FLTR TYPE': (27, 29),   # value is a filter-model index: NOT portable
    'FLTR ENV':  (24, 26),
    # FLTR page 2 - Digitakt has SRR and a PRE/POST switch, Syntakt has FENV
    'FLTR DELAY': (34, 30),
    'FLTR SRR':   (35, None),
    'FLTR BASE':  (32, 35),
    'FLTR WIDTH': (33, 36),
    'FLTR PREPOST': (44, None),
    # AMP - Digitakt has OVERDRIVE, Syntakt does not
    'AMP ATK':  (36, 38),
    'AMP HOLD': (37, 39),
    'AMP DEC':  (38, 40),
    'AMP OVERDRIVE': (39, None),
    'AMP DEL':  (40, 43),
    'AMP REV':  (41, 44),
    'AMP PAN':  (42, 45),
    'AMP VOL':  (43, 46),
}
# Both LFOs occupy interleaved slots 0..15 with the SAME indices on both
# machines - LFO1 even, LFO2 odd - exactly mirroring how their p-lock ids are
# laid out. Encoder 4 of each is DEST, whose value indexes a destination list
# that differs between the machines.
LFO_SLOTS = list(range(16))
LFO_DEST_SLOTS = {6, 7}      # LFO1 DEST = slot 6, LFO2 DEST = slot 7

# Values that must not be copied even though the slot pairs up.
SOUND_NOT_PORTABLE = {'FLTR TYPE'}

SOUND_ARRAY_OFF = 0x1E       # first u16 slot inside a sound block


# p-lock area: [param id][track][64 x u16 BE], 0xFFFF = not locked
PLOCK_REC = 130
PLOCK_N = 80
PLOCK_EMPTY = 0xFFFF
PLOCK_FREE = 0xFF          # id and track of an unused record


# --------------------------------------------------------- parameter id tables
#
# Read out of the calibration dumps: one dump per page, all encoders of that
# page locked on a single step with the values 10, 20, 30 ... 80 in encoder
# order. The VALUE then names the encoder, so pages can be paired position by
# position without assuming anything about how ids are laid out.
#
# That discipline mattered. An earlier attempt used arbitrary lock values, could
# only line up id ranges, and produced a uniform "+2" rule. The measured pairing
# below is not uniform at all, so that rule was simply wrong.
#
# Each list is in ENCODER order, left to right, not in id order.

DT_ENCODERS = {
    # Digitakt FLTR: ids are deliberately out of order here - encoders 1..4 use
    # 0x1D..0x20 and encoders 5..8 wrap back to 0x1A, 0x1B, 0x1C, 0x19.
    'FLTR': [0x1D, 0x1E, 0x1F, 0x20, 0x1A, 0x1B, 0x1C, 0x19],
    # Digitakt AMP is an AHD envelope: ATK, HOLD, DEC, then OVR, DEL, REV, PAN, VOL
    'AMP':  [0x25, 0x26, 0x27, 0x28, 0x29, 0x2A, 0x2B, 0x2C],
    # seven lanes appeared when the whole SRC page was locked
    'SRC':  [0x11, 0x12, 0x13, 0x14, 0x15, 0x16, 0x17],
    'LFO1': [0x01, 0x03, 0x05, 0x07, 0x09, 0x0B, 0x0D, 0x0F],
    'LFO2': [0x02, 0x04, 0x06, 0x08, 0x0A, 0x0C, 0x0E, 0x10],
    # measured, Digitakt A10: DELAY, SRR, BASE, WIDTH, PRE/POST
    'FLTR2': [0x23, 0x24, 0x21, 0x22, 0x2D],
}
ST_ENCODERS = {
    'FLTR': [0x20, 0x21, 0x22, 0x23, 0x1C, 0x1D, 0x1E, 0x1B],
    # Syntakt AMP switches between AHD and ADSR. Comparing the id sets of the
    # two modes (AHD dump gave 0x27,0x28,0x29,0x2C..0x2F; ADSR dump gave
    # 0x27,0x29,0x2A,0x2B,0x2C..0x2F) pins the envelope down:
    #   0x27 = ATK in both modes
    #   0x28 = HOLD, AHD only
    #   0x29 = DEC in both modes
    #   0x2A, 0x2B = SUS, REL, ADSR only
    # and 0x2C..0x2F are the four that follow the envelope on both modes.
    # measured: Syntakt B06, AMP in AHD mode, locked 10..70 in encoder order.
    # The page is ATK, HOLD, DEC, DEL, REV, PAN, VOL - seven encoders, i.e. the
    # Digitakt AMP page without OVERDRIVE, so a None is spliced in at that slot.
    'AMP_AHD': [0x27, 0x28, 0x29, None, 0x2C, 0x2D, 0x2E, 0x2F],
    'LFO1': [0x01, 0x03, 0x05, 0x07, 0x09, 0x0B, 0x0D, 0x0F],
    'LFO2': [0x02, 0x04, 0x06, 0x08, 0x0A, 0x0C, 0x0E, 0x10],
    # measured, Syntakt B07: DELAY, FENV, BASE, WIDTH. Note that 0x24 appears on
    # both machines' second filter page and means different things - SRR on
    # Digitakt, BASE on Syntakt. Matching ids across machines is meaningless.
    'FLTR2': [0x1F, 0x35, 0x24, 0x25],
}

# Digitakt parameter id -> Syntakt parameter id, by encoder position.
PLOCK_MAP: dict[int, int] = {}
for _dt, _st in zip(DT_ENCODERS['FLTR'], ST_ENCODERS['FLTR']):
    PLOCK_MAP[_dt] = _st
for _dt, _st in zip(DT_ENCODERS['AMP'], ST_ENCODERS['AMP_AHD']):
    if _st is not None:
        PLOCK_MAP[_dt] = _st
for _page in ('LFO1', 'LFO2'):
    for _dt, _st in zip(DT_ENCODERS[_page], ST_ENCODERS[_page]):
        PLOCK_MAP[_dt] = _st
# Second filter page. The pages differ - Digitakt has SRR and a PRE/POST switch,
# Syntakt has FENV - so only the three shared parameters are paired, by name.
PLOCK_MAP[0x23] = 0x1F      # DELAY
PLOCK_MAP[0x21] = 0x24      # BASE
PLOCK_MAP[0x22] = 0x25      # WIDTH

# Digitakt AMP encoder 4 is OVERDRIVE, which Syntakt does not have on that page.
# SRC has no Syntakt counterpart at all (sample engine against synth machines),
# and SRR and PRE/POST on the second filter page exist on Digitakt only. None of
# those ids appear in PLOCK_MAP - the injector drops them and says which
# parameter it dropped.
PLOCK_UNMAPPED_REASON = {
    0x28: 'Digitakt AMP OVERDRIVE, no counterpart on the Syntakt AMP page',
    0x24: 'Digitakt filter SRR, no counterpart on the Syntakt filter page',
    0x2D: 'Digitakt filter PRE/POST, no counterpart on the Syntakt filter page',
}

# Nothing rests on inference any more: every pair in PLOCK_MAP was measured with
# a disciplined-value dump on both machines.
#
# Note that pairing purely by locked value would have been wrong here. Digitakt
# has one encoder more than Syntakt on the AMP page (OVERDRIVE), so the value
# sequences slide against each other: 40 means OVERDRIVE on Digitakt and DELAY
# SEND on Syntakt. The pairing above uses the page layouts, not just the values.
PLOCK_MAP_UNCONFIRMED: set[int] = set()

# PAN is bipolar and stored with an offset of 64: dialing +63 stores 127, +60
# stores 124. Both machines encode it the same way, so no conversion is needed -
# checked because a mismatched centre would have skewed every panned track.
PAN_CENTRE = 64

# The id maps across, but the VALUE does not: LFO DEST selects a destination out
# of the machine's own parameter list, and those lists differ. Carrying the
# number over would aim the LFO at some unrelated parameter, so these locks are
# dropped by default. DEST is the fourth encoder on the LFO page.
PLOCK_VALUE_NOT_PORTABLE = {
    DT_ENCODERS['LFO1'][3]: 'LFO1 DEST',
    DT_ENCODERS['LFO2'][3]: 'LFO2 DEST',
    # FLTR encoder 7 is the filter TYPE, an enumeration of filter models, and
    # Syntakt offers different ones. The id pairs but the number does not mean
    # the same filter, so copying it would silently change the sound.
    DT_ENCODERS['FLTR'][6]: 'FLTR TYPE',
}

# Digitakt filter page 1, in encoder order (names read off the device; Syntakt's
# page 1 has the same layout):
#   ATK, DEC, SUS, REL, FREQ, RESO, TYPE, ENV depth
FLTR_ENCODER_NAMES = ['ATK', 'DEC', 'SUS', 'REL', 'FREQ', 'RESO', 'TYPE', 'ENV']
AMP_ENCODER_NAMES = ['ATK', 'HOLD', 'DEC', 'OVERDRIVE', 'DEL send', 'REV send',
                     'PAN', 'VOL']

# kept for reporting which page a dropped id came from
DT_PAGES = DT_ENCODERS
ST_PAGES = ST_ENCODERS


@dataclass
class Device:
    name: str
    dev_id: int
    pattern_size: int
    stride: int           # distance between track blocks
    hdr: int              # inter-block header, absent before block 0
    nblocks: int
    name_off: int
    tempo_off: int
    audio_tracks: range   # block indices that are audio tracks
    trig_base: int        # value written into a step that carries a trig
    fx_off: int           # start of the send-effect block, u16 big-endian each
    index_off: int | None = None


DIGITAKT = Device(
    name='Digitakt', dev_id=0x0A, pattern_size=0x6C00,
    stride=911, hdr=11, nblocks=16,
    name_off=0x6194, tempo_off=0x61A6, index_off=0x61B0,
    audio_tracks=range(0, 8),      # blocks 8..15 are the MIDI tracks
    trig_base=0x0280,
    fx_off=0x0672A,
)

SYNTAKT = Device(
    name='Syntakt', dev_id=0x16, pattern_size=0x7C00,
    stride=983, hdr=83, nblocks=13,   # 12 tracks + FX track
    name_off=0x5A8F, tempo_off=0x5AA1,
    index_off=0x5AAB,                 # confirmed: calibration A02..A10 -> 0x01..0x09
    audio_tracks=range(0, 12),        # block 12 is the FX track
    trig_base=0x0380,
    fx_off=0x068A8,
)

# Syntakt pattern-settings bytes, from the calibration series
# SCALE MODE: 0 = one length and scale for the whole pattern, 1 = per track.
# Both the "scale per track" dump (A06) and the "track 1 length 32" dump (B05)
# flip this same byte, which is what the name on the device implies.
ST_SCALE_MODE = 0x5AA8
ST_REVERB_SLOT0 = 9      # reverb occupies FX slots 9..15 in encoder order
                         # confirmed: Syntakt B04, locked 10..80 in order

# Send effects live in the pattern, not in the project settings: the values in
# this region differ from pattern to pattern on Digitakt. Found by twiddling
# delay and reverb on Syntakt (calibration A14) and then locating the same
# default signature in the Digitakt dumps.
#
# The first eight u16 are the delay, and their defaults are identical on both
# machines - 23, 0, 64, 32, 32, 96, 0, 110 - so the delay maps slot for slot.
# Reverb follows; see REVERB_SLOTS below.
FX_DELAY_COUNT = 8
DELAY_DEFAULTS = (23, 0, 64, 32, 32, 96, 0, 110)

# Reverb, measured with disciplined values on both machines.
#   Digitakt page: PRE, DEC, FREQ, GAIN, HPF, LPF, PRE/POST COMP, VOL  (8)
#   Syntakt  page: PRE, DEC, FREQ, GAIN, HPF, LPF, VOL                 (7)
# In memory Digitakt keeps VOL at slot 14 and the PRE/POST COMP switch last at
# slot 15, so the storage order is not the encoder order - the same quirk as the
# Digitakt filter page.
# Slot pairing came out exact on all seven, including a parameter that landed on
# 19 from a dialled 20 on BOTH machines, which is a strong check.
REVERB_SLOTS = [(8, 9), (9, 10), (10, 11), (11, 12), (12, 13), (13, 14), (14, 15)]
DT_REVERB_COMP_SLOT = 15    # PRE/POST COMP, no Syntakt counterpart

BY_DEV = {DIGITAKT.dev_id: DIGITAKT, SYNTAKT.dev_id: SYNTAKT}


# ------------------------------------------------------------------- pattern

@dataclass
class Step:
    index: int
    trig_raw: int                 # step u16 with the parity bit masked off
    note: int | None = None
    velocity: int | None = None
    length: int | None = None
    condition: int | None = None
    micro: int = 0                # signed microtiming, 0 = on the grid
    extra: dict = field(default_factory=dict)

    @property
    def has_trig(self) -> bool:
        return self.trig_raw != 0

    @property
    def retrig(self) -> bool:
        return bool(self.trig_raw & TRIG_RETRIG)


@dataclass
class Track:
    index: int
    header: bytes
    steps: list[Step]

    @property
    def trigs(self) -> list[Step]:
        return [s for s in self.steps if s.has_trig]


class Pattern:
    def __init__(self, msg: Message):
        self.msg = msg
        self.dev = BY_DEV[msg.dev]
        if len(msg.data) != self.dev.pattern_size:
            raise ValueError(f'{self.dev.name} pattern should be '
                             f'{self.dev.pattern_size} bytes, got {len(msg.data)}')
        self.data = bytearray(msg.data)

    # --- identity -----------------------------------------------------------
    @property
    def index(self) -> int:
        return self.msg.index

    @property
    def slot(self) -> str:
        i = self.index
        return f'{BANKS[i // 16]}{i % 16 + 1:02d}'

    @property
    def pattern_name(self) -> str:
        raw = bytes(self.data[self.dev.name_off:self.dev.name_off + 18])
        # latin-1, not ascii: Elektron's character set goes past 0x7F and at
        # least one pattern here uses it (N2S + 0xDC). latin-1 gives every byte
        # its own code point, so a get/set round trip stays lossless.
        return raw.split(b'\x00')[0].decode('latin-1')

    @pattern_name.setter
    def pattern_name(self, s: str):
        b = s.encode('latin-1')[:17].ljust(18, b'\x00')
        self.data[self.dev.name_off:self.dev.name_off + 18] = b

    @property
    def bpm(self) -> float:
        o = self.dev.tempo_off
        return int.from_bytes(self.data[o:o + 2], 'big') / 120

    @bpm.setter
    def bpm(self, v: float):
        raw = round(v * 120)
        self.data[self.dev.tempo_off:self.dev.tempo_off + 2] = raw.to_bytes(2, 'big')

    # --- track blocks -------------------------------------------------------
    def _body_slice(self, t: int) -> slice:
        start = t * self.dev.stride
        return slice(start, start + BODY_LEN)

    def block_header(self, t: int) -> bytes:
        if t == 0:
            return b''
        start = t * self.dev.stride
        return bytes(self.data[start - self.dev.hdr:start])

    def track(self, t: int) -> Track:
        body = bytes(self.data[self._body_slice(t)])
        steps = []
        for s in range(STEPS):
            raw = int.from_bytes(body[STEP_OFF + 2 * s: STEP_OFF + 2 * s + 2], 'big')
            st = Step(index=s, trig_raw=raw & ~STEP_PARITY)
            for k, off in ARR.items():
                v = body[off + s]
                if k in SPARSE:
                    setattr(st, k, None if v == 0xFF else v)
                elif k == 'micro':
                    st.micro = v - 256 if v > 127 else v
                else:
                    st.extra[k] = v
            steps.append(st)
        return Track(index=t, header=self.block_header(t), steps=steps)

    def tracks(self, audio_only=True) -> list[Track]:
        rng = self.dev.audio_tracks if audio_only else range(self.dev.nblocks)
        return [self.track(t) for t in rng]

    @property
    def is_empty(self) -> bool:
        return all(not tr.trigs for tr in self.tracks(audio_only=False))

    # --- writing ------------------------------------------------------------
    def set_step(self, t: int, s: int, trig: int | None,
                 note: int | None = None, velocity: int | None = None,
                 length: int | None = None, micro: int = 0,
                 condition: int | None = None):
        """trig=None clears the step. trig is the device's trig_base plus flags."""
        base = self._body_slice(t).start
        parity = STEP_PARITY if s % 2 else 0
        val = 0 if trig is None else (trig & ~STEP_PARITY)
        o = base + STEP_OFF + 2 * s
        self.data[o:o + 2] = (val | parity).to_bytes(2, 'big')
        for k, v in (('note', note), ('velocity', velocity),
                     ('length', length), ('condition', condition)):
            self.data[base + ARR[k] + s] = 0xFF if v is None else v
        self.data[base + ARR['micro'] + s] = micro & 0xFF

    # --- p-locks ------------------------------------------------------------
    @property
    def plock_off(self) -> int:
        d = self.dev
        return 900 + (d.nblocks - 1) * d.stride + d.hdr + 4

    def plock_lanes(self) -> list[tuple[int, int, int, dict[int, int]]]:
        """[(record, param_id, track, {step: value})] for every lane in use."""
        out = []
        for r in range(PLOCK_N):
            b = self.plock_off + r * PLOCK_REC
            pid, trk = self.data[b], self.data[b + 1]
            if pid == PLOCK_FREE and trk == PLOCK_FREE:
                continue
            vals = {}
            for s in range(STEPS):
                v = int.from_bytes(self.data[b + 2 + 2 * s: b + 4 + 2 * s], 'big')
                if v != PLOCK_EMPTY:
                    vals[s] = v
            if vals:
                out.append((r, pid, trk, vals))
        return out

    def clear_plock_record(self, r: int):
        b = self.plock_off + r * PLOCK_REC
        self.data[b] = PLOCK_FREE
        self.data[b + 1] = PLOCK_FREE
        self.data[b + 2:b + PLOCK_REC] = b'\xff' * (PLOCK_REC - 2)

    def free_plock_records(self) -> list[int]:
        used = {r for r, *_ in self.plock_lanes()}
        return [r for r in range(PLOCK_N) if r not in used]

    def write_plock_lane(self, r: int, param_id: int, track: int,
                         values: dict[int, int]):
        b = self.plock_off + r * PLOCK_REC
        self.data[b] = param_id
        self.data[b + 1] = track
        self.data[b + 2:b + PLOCK_REC] = b'\xff' * (PLOCK_REC - 2)
        for s, v in values.items():
            self.data[b + 2 + 2 * s: b + 4 + 2 * s] = v.to_bytes(2, 'big')

    def track_length(self, t: int) -> int:
        """Length of track t in steps, from the settings block that follows
        the track's arrays."""
        return self.data[settings_off(self.dev, t)
                         + TRACK_LENGTH_OFF[self.dev.dev_id]]

    def clear_track(self, t: int):
        for s in range(STEPS):
            self.set_step(t, s, None)

    def to_message(self) -> Message:
        return Message(dev=self.msg.dev, cmd=self.msg.cmd, index=self.msg.index,
                       data=bytes(self.data), raw_header=self.msg.raw_header)

    def to_sysex(self, index: int | None = None) -> bytes:
        m = self.to_message()
        if index is not None:
            hdr = bytearray(m.raw_header)
            hdr[9] = index
            m.raw_header = bytes(hdr)
            m.index = index
            if self.dev.index_off is not None:
                d = bytearray(m.data)
                d[self.dev.index_off] = index
                m.data = bytes(d)
        return m.build()


def load_patterns(path: str) -> dict[int, Pattern]:
    with open(path, 'rb') as f:
        data = f.read()
    bad = check_clean(data)
    if bad:
        raise ValueError(
            f'{path}: {len(bad)} bytes cannot occur inside SysEx '
            f'(first at 0x{bad[0][0]:x} = 0x{bad[0][1]:02x}). The dump is damaged; '
            f're-dump one pattern at a time.')
    out = {}
    for raw in split_sysex(data):
        m = Message.parse(raw)
        if m.cmd == CMD_PATTERN:
            out[m.index] = Pattern(m)
    return out
