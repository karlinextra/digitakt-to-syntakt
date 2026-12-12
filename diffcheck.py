"""Safety check: which byte ranges differ between the donor pattern and our
generated pattern, and do they all fall inside regions we intended to touch?

    python diffcheck.py examples/syntakt_donor_init.syx out/A01.syx

Exit code 1 if any byte outside those regions changed.
"""
import sys
if len(sys.argv) != 3:
    raise SystemExit(__doc__)
from elektron import (split_sysex, Message, Pattern, SYNTAKT, BODY_LEN,
                      STEP_OFF, ARR, PLOCK_REC, PLOCK_N, STEPS,
                      FX_DELAY_COUNT, REVERB_SLOTS, SOUND_PARAMS,
                      LFO_SLOTS, SETTINGS_PARAMS, SOUND_ARRAY_OFF,
                      settings_off)

a = Pattern(Message.parse(split_sysex(open(sys.argv[1], 'rb').read())[0]))
b = Pattern(Message.parse(split_sysex(open(sys.argv[2], 'rb').read())[0]))
A, B = bytes(a.data), bytes(b.data)
print(f'donor {len(A)} B, output {len(B)} B')
assert len(A) == len(B)

# build the set of offsets we consider legitimate to change
allowed = {}
for t in SYNTAKT.audio_tracks:
    base = t * SYNTAKT.stride
    for s in range(64):
        allowed[base + STEP_OFF + 2*s] = f'T{t+1} step{s} trig hi'
        allowed[base + STEP_OFF + 2*s + 1] = f'T{t+1} step{s} trig lo'
    for k in ('note', 'velocity', 'length', 'micro', 'condition'):
        for s in range(64):
            allowed[base + ARR[k] + s] = f'T{t+1} step{s} {k}'
p0 = b.plock_off
for r in range(PLOCK_N):
    base = p0 + r * PLOCK_REC
    allowed[base] = f'p-lock rec{r} param id'
    allowed[base + 1] = f'p-lock rec{r} track'
    for s in range(STEPS):
        allowed[base + 2 + 2 * s] = f'p-lock rec{r} step{s}'
        allowed[base + 3 + 2 * s] = f'p-lock rec{r} step{s}'
for i in range(2 * FX_DELAY_COUNT):
    allowed[SYNTAKT.fx_off + i] = 'send delay parameter'
for _a, _b in REVERB_SLOTS:
    allowed[SYNTAKT.fx_off + 2 * _b] = 'send reverb parameter'
    allowed[SYNTAKT.fx_off + 2 * _b + 1] = 'send reverb parameter'
ST_SND, ST_SND_STRIDE = 0x5C2E, 263
for _t in SYNTAKT.audio_tracks:
    _b = settings_off(SYNTAKT, _t)
    for _name, (_d, _s) in SETTINGS_PARAMS.items():
        allowed[_b + _s] = f'T{_t+1} track default {_name}'
    _slots = [v for k, (d, v) in SOUND_PARAMS.items() if v is not None]
    for _sl in _slots + list(LFO_SLOTS):
        _o = ST_SND + _t * ST_SND_STRIDE + SOUND_ARRAY_OFF + 2 * _sl
        allowed[_o] = f'T{_t+1} sound slot {_sl}'
        allowed[_o + 1] = f'T{_t+1} sound slot {_sl}'
for i in range(18):
    allowed[SYNTAKT.name_off + i] = f'pattern name byte {i}'
allowed[SYNTAKT.tempo_off] = 'tempo hi'
allowed[SYNTAKT.tempo_off + 1] = 'tempo lo'
allowed[0x5AAB] = 'in-body pattern index'

diffs = [o for o in range(len(A)) if A[o] != B[o]]
print(f'{len(diffs)} bytes differ')
unexpected = [o for o in diffs if o not in allowed]
print(f'unexpected changes: {len(unexpected)}')
for o in unexpected[:30]:
    print(f'  0x{o:05x}: 0x{A[o]:02x} -> 0x{B[o]:02x}')

# summarise by category
import collections
cat = collections.Counter()
for o in diffs:
    label = allowed.get(o, 'UNEXPECTED')
    cat[label.split(' step')[0] if ' step' in label else label] += 1
for k, v in sorted(cat.items()):
    print(f'  {k}: {v} bytes')
sys.exit(1 if unexpected else 0)
