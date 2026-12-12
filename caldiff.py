"""Differential analysis of a calibration series.

Takes a .syx holding several pattern dumps, treats the first as the untouched
baseline, and reports for every other pattern exactly which fields changed,
labelled by structure.

    python caldiff.py calibration/syntakt/cal_01.syx
    python caldiff.py calibration/syntakt/cal2_01.syx --baseline 4
"""
import argparse, collections, sys

from elektron import (split_sysex, Message, Pattern, BODY_LEN, STEP_OFF, ARR,
                      STEPS, STEP_PARITY, PLOCK_REC, PLOCK_N, PLOCK_EMPTY)


def plock_start(dev):
    return 900 + (dev.nblocks - 1) * dev.stride + dev.hdr + 4


def label(dev, off):
    """Name the structure a byte belongs to."""
    array_end = 900 + (dev.nblocks - 1) * dev.stride
    if off < array_end:
        # inside the track-block array
        if off < 900:
            t, rel = 0, off
        else:
            k = (off - 900) // dev.stride
            within = (off - 900) % dev.stride
            if within < dev.hdr:
                return f'T{k + 2} block header +{within}'
            t, rel = k + 1, within - dev.hdr
        tag = f'T{t + 1}'
        if rel < 4:
            return f'{tag} body header +{rel}'
        if rel < 4 + 128:
            s = (rel - 4) // 2
            return f'{tag} step{s} trig {"hi" if (rel - 4) % 2 == 0 else "lo"}'
        for k, o in ARR.items():
            if o <= rel < o + STEPS:
                return f'{tag} step{rel - o} {k}'
        return f'{tag} body +0x{rel:03x} (reserved)'
    p0 = plock_start(dev)
    if off < p0:
        return f'gap before p-locks +{off - array_end}'
    if off < p0 + PLOCK_REC * PLOCK_N:
        r = (off - p0) // PLOCK_REC
        rel = (off - p0) % PLOCK_REC
        if rel == 0:
            return f'p-lock rec{r} param id'
        if rel == 1:
            return f'p-lock rec{r} track'
        s = (rel - 2) // 2
        return f'p-lock rec{r} step{s} {"hi" if (rel - 2) % 2 == 0 else "lo"}'
    if dev.name_off <= off < dev.name_off + 18:
        return 'pattern name'
    if off in (dev.tempo_off, dev.tempo_off + 1):
        return 'tempo'
    if dev.index_off is not None and off == dev.index_off:
        return 'pattern index'
    return f'after p-locks 0x{off:05x}'


def plocks(p):
    """[(record, param_id, track, {step: value})] for every non-empty lane"""
    dev, p0, out = p.dev, plock_start(p.dev), []
    for r in range(PLOCK_N):
        b = p0 + r * PLOCK_REC
        pid, trk = p.data[b], p.data[b + 1]
        vals = {}
        for s in range(STEPS):
            v = int.from_bytes(p.data[b + 2 + 2 * s: b + 4 + 2 * s], 'big')
            if v != PLOCK_EMPTY:
                vals[s] = v
        if vals and not (pid == 0xFF and trk == 0xFF):
            out.append((r, pid, trk, vals))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('files', nargs='+')
    ap.add_argument('--baseline', type=int, default=0,
                    help='index of the untouched pattern (default 0)')
    ap.add_argument('--verbose', action='store_true',
                    help='list every differing byte, not just a summary')
    args = ap.parse_args()

    pats = []
    for f in args.files:
        for m in split_sysex(open(f, 'rb').read()):
            msg = Message.parse(m)
            if msg.cmd == 0x50:
                pats.append(Pattern(msg))
    print(f'{len(pats)} patterns: {", ".join(p.slot for p in pats)}')

    base = pats[args.baseline]
    dev = base.dev
    A = bytes(base.data)
    print(f'baseline: {base.slot}\n')

    for p in pats:
        if p is base:
            continue
        B = bytes(p.data)
        diffs = [o for o in range(len(A)) if A[o] != B[o]]
        print(f'=== {p.slot} vs {base.slot}: {len(diffs)} bytes differ ===')
        if not diffs:
            print('  identical\n')
            continue

        groups = collections.OrderedDict()
        for o in diffs:
            groups.setdefault(label(dev, o), []).append(o)
        for name, offs in groups.items():
            if len(offs) == 1:
                o = offs[0]
                print(f'  {name:38s} 0x{o:05x}  0x{A[o]:02x} -> 0x{B[o]:02x}')
            else:
                sample = ', '.join(f'0x{A[o]:02x}->0x{B[o]:02x}' for o in offs[:4])
                print(f'  {name:38s} {len(offs)} bytes  {sample}'
                      + ('' if len(offs) <= 4 else ' ...'))

        # step-level view of the first track that changed
        for t in range(dev.nblocks):
            ta, tb = base.track(t), p.track(t)
            changed = [s for s in range(STEPS)
                       if (ta.steps[s].trig_raw != tb.steps[s].trig_raw
                           or ta.steps[s].note != tb.steps[s].note
                           or ta.steps[s].velocity != tb.steps[s].velocity
                           or ta.steps[s].length != tb.steps[s].length
                           or ta.steps[s].condition != tb.steps[s].condition
                           or ta.steps[s].micro != tb.steps[s].micro
                           or ta.steps[s].extra != tb.steps[s].extra)]
            for s in changed[:6]:
                x, y = ta.steps[s], tb.steps[s]
                bits = []
                if x.trig_raw != y.trig_raw:
                    bits.append(f'trig 0x{x.trig_raw:04x}->0x{y.trig_raw:04x}')
                for k in ('note', 'velocity', 'length', 'condition', 'micro'):
                    if getattr(x, k) != getattr(y, k):
                        bits.append(f'{k} {getattr(x, k)}->{getattr(y, k)}')
                for k in x.extra:
                    if x.extra[k] != y.extra[k]:
                        bits.append(f'{k} {x.extra[k]}->{y.extra[k]}')
                print(f'    T{t+1} step{s}: ' + ', '.join(bits))

        pa, pb = plocks(base), plocks(p)
        newlanes = [l for l in pb if l[:3] not in [x[:3] for x in pa]]
        if newlanes:
            print(f'  new p-lock lanes: {len(newlanes)}')
            for r, pid, trk, vals in newlanes:
                items = ', '.join(f'step{s}=0x{v:04x}' for s, v in list(vals.items())[:4])
                print(f'    rec{r:3d} param id 0x{pid:02x} track 0x{trk:02x} '
                      f'({len(vals)} steps)  {items}')
        print()


if __name__ == '__main__':
    main()
