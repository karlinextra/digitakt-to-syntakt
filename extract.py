"""Extract a Digitakt project dump into JSON, a text report and .mid files.

    python extract.py my_digitakt.syx out

Writes out/patterns.json, out/report.txt (a step grid per track) and one .mid
per non-empty pattern in out/mid - channels 1-8 are Digitakt tracks 1-8.
"""
import json, os, struct, sys
from elektron import load_patterns, Pattern, STEPS

PPQ = 96
TICKS_PER_STEP = PPQ // 4      # 16th-note grid


def pattern_dict(p: Pattern) -> dict:
    d = {'slot': p.slot, 'index': p.index, 'name': p.pattern_name,
         'bpm': p.bpm, 'tracks': {}}
    for tr in p.tracks():
        trigs = tr.trigs
        if not trigs:
            continue
        d['tracks'][tr.index + 1] = {
            'header': tr.header.hex(' '),
            'trig_count': len(trigs),
            'steps': [
                {'step': s.index, 'trig': f'0x{s.trig_raw:04x}',
                 'note': s.note, 'velocity': s.velocity, 'length': s.length,
                 **({'microtiming': s.micro} if s.micro else {}),
                 **{k: v for k, v in s.extra.items() if v not in (0, 0xFF)}}
                for s in trigs
            ],
        }
    return d


def report_lines(p: Pattern) -> list[str]:
    out = [f'{p.slot}  {p.pattern_name or "(no name)"}  {p.bpm:g} BPM']
    for tr in p.tracks():
        trigs = tr.trigs
        if not trigs:
            continue
        grid = ''.join('X' if s.has_trig else '.' for s in tr.steps)
        out.append(f'  T{tr.index + 1}  {grid[:16]} {grid[16:32]} '
                   f'{grid[32:48]} {grid[48:]}   ({len(trigs)} trigs)')
        notes = {s.note for s in trigs if s.note is not None}
        if notes:
            out.append(f'       notes: {sorted(notes)}')
        vels = {s.velocity for s in trigs if s.velocity is not None}
        if vels:
            out.append(f'       velocity: {sorted(vels)}')
        micro = {s.index: s.micro for s in trigs if s.micro}
        if micro:
            out.append(f'       microtiming: {micro}')
    return out


# ------------------------------------------------------------------ MIDI file

def vlq(n: int) -> bytes:
    b = [n & 0x7F]
    n >>= 7
    while n:
        b.append((n & 0x7F) | 0x80)
        n >>= 7
    return bytes(reversed(b))


def midi_track(events: list[tuple[int, bytes]]) -> bytes:
    events.sort(key=lambda e: e[0])
    body, prev = bytearray(), 0
    for t, ev in events:
        body += vlq(t - prev) + ev
        prev = t
    body += vlq(0) + b'\xff\x2f\x00'
    return b'MTrk' + struct.pack('>I', len(body)) + bytes(body)


def write_midi(p: Pattern, path: str, default_note=60, default_vel=100):
    tracks = []
    us_per_qn = int(60_000_000 / p.bpm)
    meta = [(0, b'\xff\x51\x03' + us_per_qn.to_bytes(3, 'big'))]
    name = (p.pattern_name or p.slot).encode('ascii', 'replace')
    meta.append((0, b'\xff\x03' + vlq(len(name)) + name))
    tracks.append(midi_track(meta))

    for tr in p.tracks():
        trigs = tr.trigs
        if not trigs:
            continue
        ch = tr.index & 0x0F
        ev = []
        for s in trigs:
            note = s.note if s.note is not None else default_note
            vel = s.velocity if s.velocity is not None else default_vel
            on = s.index * TICKS_PER_STEP
            dur = TICKS_PER_STEP
            ev.append((on, bytes([0x90 | ch, note & 0x7F, vel & 0x7F])))
            ev.append((on + dur, bytes([0x80 | ch, note & 0x7F, 0])))
        tracks.append(midi_track(ev))

    hdr = b'MThd' + struct.pack('>IHHH', 6, 1, len(tracks), PPQ)
    with open(path, 'wb') as f:
        f.write(hdr + b''.join(tracks))


def main(src: str, outdir: str):
    pats = load_patterns(src)
    os.makedirs(outdir, exist_ok=True)
    os.makedirs(os.path.join(outdir, 'mid'), exist_ok=True)

    used = {i: p for i, p in sorted(pats.items()) if not p.is_empty}
    print(f'{len(pats)} patterns, {len(used)} non-empty')

    doc = [pattern_dict(p) for p in used.values()]
    with open(os.path.join(outdir, 'patterns.json'), 'w', encoding='utf-8') as f:
        json.dump(doc, f, indent=2, ensure_ascii=False)

    lines = []
    for p in used.values():
        lines += report_lines(p)
        lines.append('')
    with open(os.path.join(outdir, 'report.txt'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines))

    for p in used.values():
        safe = ''.join(c if c.isalnum() or c in ' -_' else '_'
                       for c in (p.pattern_name or 'unnamed')).strip() or 'unnamed'
        write_midi(p, os.path.join(outdir, 'mid', f'{p.slot} {safe}.mid'))

    print(f'wrote {outdir}/patterns.json, report.txt and {len(used)} .mid files')
    print('\n'.join(lines[:24]))


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2])
