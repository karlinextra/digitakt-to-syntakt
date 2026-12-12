"""Compare a pattern we sent with the same pattern dumped back from the device.

Every differing byte is labelled with the structure it falls in, so device-side
rewrites become readable instead of being a pile of offsets.

    python roundtrip.py out/A01.syx dumps/A01_back.syx
"""
import collections, sys

from elektron import (split_sysex, Message, Pattern, BODY_LEN, STEP_OFF, ARR,
                      STEPS, PLOCK_REC, PLOCK_N)


def label_map(dev):
    """offset -> human label, for every byte we can name"""
    lab = {}
    for t in range(dev.nblocks):
        base = t * dev.stride
        tag = f'T{t + 1}' if t < dev.nblocks - 1 else 'FX/last'
        if t:
            for i in range(dev.hdr):
                lab[base - dev.hdr + i] = f'{tag} block header +{i}'
        for i in range(4):
            lab[base + i] = f'{tag} body header +{i}'
        for s in range(STEPS):
            lab[base + STEP_OFF + 2 * s] = f'{tag} step{s} trig hi'
            lab[base + STEP_OFF + 2 * s + 1] = f'{tag} step{s} trig lo'
        for k, off in ARR.items():
            for s in range(STEPS):
                lab[base + off + s] = f'{tag} step{s} {k}'
    plock0 = 900 + (dev.nblocks - 1) * dev.stride + dev.hdr + 4
    for r in range(PLOCK_N):
        b = plock0 + r * PLOCK_REC
        lab[b] = f'p-lock rec{r} param id'
        lab[b + 1] = f'p-lock rec{r} track'
        for s in range(STEPS):
            lab[b + 2 + 2 * s] = f'p-lock rec{r} step{s} hi'
            lab[b + 3 + 2 * s] = f'p-lock rec{r} step{s} lo'
    for i in range(18):
        lab[dev.name_off + i] = 'pattern name'
    lab[dev.tempo_off] = 'tempo'
    lab[dev.tempo_off + 1] = 'tempo'
    if dev.index_off is not None:
        lab[dev.index_off] = 'pattern index'
    return lab


def load(path):
    msgs = split_sysex(open(path, 'rb').read())
    if len(msgs) != 1:
        raise SystemExit(f'{path}: expected 1 message, got {len(msgs)}')
    return Pattern(Message.parse(msgs[0]))


def main(sent_path, back_path):
    sent, back = load(sent_path), load(back_path)
    print(f'sent     : {sent.dev.name} {sent.slot} {sent.pattern_name!r} {sent.bpm:g} BPM')
    print(f'received : {back.dev.name} {back.slot} {back.pattern_name!r} {back.bpm:g} BPM')
    A, B = bytes(sent.data), bytes(back.data)
    if len(A) != len(B):
        print(f'!! size differs: {len(A)} vs {len(B)}')
        return 1

    diffs = [o for o in range(len(A)) if A[o] != B[o]]
    print(f'\n{len(diffs)} of {len(A)} bytes differ')
    if not diffs:
        print('IDENTICAL - the device stored exactly what we built.')
        return 0

    # index_off is only set when the injector patched it; label it anyway
    sent.dev.index_off = sent.dev.index_off or 0x5AAB
    lab = label_map(sent.dev)
    groups = collections.Counter()
    for o in diffs:
        name = lab.get(o, f'unlabelled 0x{o:05x}')
        groups[name.split(' step')[0] if ' step' in name else name] += 1
    print('\nby structure:')
    for k, v in sorted(groups.items(), key=lambda kv: -kv[1]):
        print(f'  {v:5d}  {k}')

    print('\nfirst 40 differing bytes:')
    for o in diffs[:40]:
        print(f'  0x{o:05x}  sent 0x{A[o]:02x} -> device 0x{B[o]:02x}   '
              f'{lab.get(o, "unlabelled")}')

    # per-track trig comparison, the thing that actually matters musically
    print('\ntrigs per track:')
    for t in range(sent.dev.nblocks):
        a, b = sent.track(t), back.track(t)
        na, nb = len(a.trigs), len(b.trigs)
        mark = '' if na == nb else '   <-- differs'
        if na or nb:
            print(f'  T{t + 1:2d}  sent {na:3d}  device {nb:3d}{mark}')
    return 0


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    sys.exit(main(sys.argv[1], sys.argv[2]))
