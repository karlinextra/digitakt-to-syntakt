"""Build a Syntakt pattern SysEx from a Digitakt pattern, using a real Syntakt
pattern as donor. The donor supplies everything that has no Digitakt
counterpart - machines, SYN pages, kit, the FX track. The Digitakt pattern
supplies trigs, notes, velocity, microtiming, trig conditions, p-locks, the
delay and reverb settings, the base FLTR / AMP / LFO values, name and tempo.

    python inject.py --dt my_digitakt.syx --donor examples/syntakt_donor_init.syx \
                     --slot A05 --target A01 --out out/A01.syx

    python inject.py ... --batch A01,A05,A09,B01 --target A01 --outdir out
    python inject.py ... --batch all --same-slot --outdir out

Track mapping: Digitakt audio tracks 1..8 go to Syntakt tracks 1..8. On Syntakt
T1-T8 are the digital tracks and T9-T12 the analog ones, so this keeps the
track numbers lined up and leaves the analog tracks to the donor. Change with
--track-offset.
"""
from __future__ import annotations

import argparse, collections, os, sys
from elektron import (load_patterns, split_sysex, Message, Pattern,
                      SYNTAKT, DIGITAKT, BANKS, STEPS, check_clean,
                      PLOCK_MAP, PLOCK_MAP_UNCONFIRMED, DT_PAGES,
                      PLOCK_VALUE_NOT_PORTABLE, PLOCK_UNMAPPED_REASON,
                      FX_DELAY_COUNT, DELAY_DEFAULTS, REVERB_SLOTS,
                      condition_dt_to_st, SOUND_PARAMS, SOUND_NOT_PORTABLE,
                      LFO_SLOTS, LFO_DEST_SLOTS, SETTINGS_PARAMS,
                      SOUND_ARRAY_OFF, settings_off)


def parse_slot(s: str) -> int:
    s = s.strip().upper()
    bank = BANKS.index(s[0])
    return bank * 16 + int(s[1:]) - 1


def load_donor(path: str) -> Pattern:
    data = open(path, 'rb').read()
    bad = check_clean(data)
    if bad:
        raise SystemExit(f'donor {path} is damaged: {len(bad)} illegal bytes '
                         f'(first at 0x{bad[0][0]:x}). Re-dump it.')
    msgs = split_sysex(data)
    if len(msgs) != 1:
        raise SystemExit(f'donor should contain exactly one pattern message, '
                         f'found {len(msgs)}')
    p = Pattern(Message.parse(msgs[0]))
    if p.dev is not SYNTAKT:
        raise SystemExit(f'donor is a {p.dev.name} pattern, need Syntakt')
    return p


def convert(dt: Pattern, donor_bytes: bytes, donor: Pattern,
            track_offset: int, copy_length: bool,
            keep_unmapped: bool = False,
            copy_conditions: bool = True) -> tuple[Pattern, list[str]]:
    st = Pattern(Message.parse(donor_bytes))
    notes = []

    extrapolated = set()
    dest = {tr.index + track_offset for tr in dt.tracks()}
    # wipe the sequencer of the tracks we are about to write; the FX track is
    # never touched. With keep_unmapped the donor's other tracks survive.
    for t in SYNTAKT.audio_tracks:
        if t in dest or not keep_unmapped:
            st.clear_track(t)

    for tr in dt.tracks():                      # Digitakt blocks 0..7
        dst = tr.index + track_offset
        if dst not in SYNTAKT.audio_tracks:
            if tr.trigs:
                notes.append(f'  ! DT track {tr.index+1} has {len(tr.trigs)} trigs '
                             f'but maps outside Syntakt tracks - dropped')
            continue
        for s in tr.steps:
            if not s.has_trig:
                continue
            # keep the low flag bit, rebase onto the Syntakt trig value
            trig = SYNTAKT.trig_base | (s.trig_raw & 0x0001)
            if s.trig_raw & 0xF000:
                notes.append(f'  ~ DT T{tr.index+1} step {s.index}: high flag bits '
                             f'0x{s.trig_raw:04x} not carried over')
            cond = None
            if copy_conditions and s.condition is not None:
                cond, measured = condition_dt_to_st(s.condition)
                if cond is None:
                    notes.append(f'  ~ T{tr.index+1} step {s.index}: trig condition '
                                 f'{s.condition} is outside the calibrated table '
                                 f'- dropped')
                elif not measured:
                    extrapolated.add(s.condition)
            st.set_step(dst, s.index, trig,
                        note=s.note, velocity=s.velocity,
                        length=s.length if copy_length else None,
                        micro=s.micro, condition=cond)

    if extrapolated:
        notes.append(f'  ~ trig conditions {sorted(extrapolated)} are past the '
                     f'calibrated range; translated by continuing the measured '
                     f'step of 2')
    st.pattern_name = dt.pattern_name or dt.slot
    st.bpm = dt.bpm
    return st, notes


DT_SND, DT_SND_STRIDE = 0x6224, 160
ST_SND, ST_SND_STRIDE = 0x5C2E, 263


def _sound_slot_off(dev_snd, stride, track, slot):
    return dev_snd + track * stride + SOUND_ARRAY_OFF + 2 * slot


def transfer_sound_params(dt: Pattern, st: Pattern, track_offset: int,
                          carry_lfo_dest: bool) -> list[str]:
    """Copy the base ('parent') page values: FLTR, AMP, both LFOs, and the
    per-track sequencer defaults. Machine and SYN/SRC settings are left alone -
    a Digitakt sample engine has no counterpart on a Syntakt machine."""
    notes = []
    moved = collections.Counter()
    for tr in dt.tracks():
        dst = tr.index + track_offset
        if dst not in SYNTAKT.audio_tracks:
            continue

        # per-track sequencer defaults, in the settings block after the arrays
        a = settings_off(dt.dev, tr.index)
        b = settings_off(st.dev, dst)
        for name, (d_off, s_off) in SETTINGS_PARAMS.items():
            st.data[b + s_off] = dt.data[a + d_off]
            moved[name] += 1

        # sound-block parameters
        for name, (d_slot, s_slot) in SOUND_PARAMS.items():
            if s_slot is None or name in SOUND_NOT_PORTABLE:
                continue
            o = _sound_slot_off(DT_SND, DT_SND_STRIDE, tr.index, d_slot)
            n = _sound_slot_off(ST_SND, ST_SND_STRIDE, dst, s_slot)
            st.data[n:n + 2] = dt.data[o:o + 2]
            moved[name] += 1

        # both LFOs share the same slot numbers on the two machines
        for sl in LFO_SLOTS:
            if sl in LFO_DEST_SLOTS and not carry_lfo_dest:
                continue
            o = _sound_slot_off(DT_SND, DT_SND_STRIDE, tr.index, sl)
            n = _sound_slot_off(ST_SND, ST_SND_STRIDE, dst, sl)
            st.data[n:n + 2] = dt.data[o:o + 2]
            moved['LFO slots'] += 1

    if not moved:
        return notes
    ntracks = len(list(dt.tracks()))
    per_track = sum(moved.values()) // max(ntracks, 1)
    notes.append(f'  sound params: {per_track} values per track on {ntracks} '
                 f'tracks (FLTR, AMP, LFO1, LFO2, plus NOTE/VEL/LEN/PROB)')
    skipped = [n for n, (d, t) in SOUND_PARAMS.items() if t is None]
    skipped += sorted(SOUND_NOT_PORTABLE)
    if not carry_lfo_dest:
        skipped.append('LFO1/LFO2 DEST')
    notes.append(f'  sound params not carried: {", ".join(skipped)}')
    return notes


def transfer_reverb(dt: Pattern, st: Pattern) -> list[str]:
    """Reverb: seven parameters that pair slot for slot once Digitakt's extra
    PRE/POST COMP switch is left behind. See REVERB_SLOTS."""
    src, dst = dt.dev.fx_off, st.dev.fx_off
    moved = 0
    for a, b in REVERB_SLOTS:
        v = dt.data[src + 2*a: src + 2*a + 2]
        if st.data[dst + 2*b: dst + 2*b + 2] != v:
            moved += 1
        st.data[dst + 2*b: dst + 2*b + 2] = v
    vals = ', '.join(str(dt.data[src + 2*a]) for a, _ in REVERB_SLOTS)
    if not moved:
        return ['  reverb: same as the donor, nothing to do']
    return [f'  reverb: copied 7 parameters ({vals}); '
            f'Digitakt PRE/POST COMP has no Syntakt counterpart and is dropped']


def transfer_delay(dt: Pattern, st: Pattern) -> list[str]:
    """Send-effect delay: eight u16 whose defaults are identical on both
    machines, so the block copies slot for slot."""
    src, dst = dt.dev.fx_off, st.dev.fx_off
    before = [int.from_bytes(st.data[dst + 2*i: dst + 2*i + 2], 'big')
              for i in range(FX_DELAY_COUNT)]
    vals = [int.from_bytes(dt.data[src + 2*i: src + 2*i + 2], 'big')
            for i in range(FX_DELAY_COUNT)]
    st.data[dst: dst + 2*FX_DELAY_COUNT] = dt.data[src: src + 2*FX_DELAY_COUNT]
    if vals == list(before):
        return ['  delay: same as the donor, nothing to do']
    shown = ', '.join(str(v >> 8) for v in vals)
    at_default = list(DELAY_DEFAULTS) == [v >> 8 for v in vals]
    return [f'  delay: copied 8 parameters ({shown})'
            + (' - these are the factory defaults' if at_default else '')]


def transfer_plocks(dt: Pattern, st: Pattern, track_offset: int,
                    allow_unconfirmed: bool,
                    allow_lfo_dest: bool = False) -> list[str]:
    """Carry p-lock lanes across, translating parameter ids (see PLOCK_MAP)."""
    notes = []
    src = dt.plock_lanes()
    if not src:
        return notes

    # drop the donor's own lanes on the tracks we are about to write
    dest_tracks = {tr.index + track_offset for tr in dt.tracks()}
    for r, pid, trk, _ in st.plock_lanes():
        if trk in dest_tracks:
            st.clear_plock_record(r)

    free = st.free_plock_records()
    carried = dropped = 0
    src_pages = {pid: page for page, ids in DT_PAGES.items() for pid in ids}

    for _r, pid, trk, vals in src:
        dst_track = trk + track_offset
        if dst_track not in dest_tracks:
            continue
        st_id = PLOCK_MAP.get(pid)
        if st_id is None:
            why = PLOCK_UNMAPPED_REASON.get(pid)
            if why is None:
                page = src_pages.get(pid, 'page not identified')
                why = f'{page}, no Syntakt counterpart'
            notes.append(f'  ~ p-lock dropped: DT param 0x{pid:02x} on T{trk+1}, '
                         f'{len(vals)} steps - {why}')
            dropped += 1
            continue
        if pid in PLOCK_VALUE_NOT_PORTABLE and not allow_lfo_dest:
            notes.append(f'  ~ p-lock dropped: {PLOCK_VALUE_NOT_PORTABLE[pid]} '
                         f'on T{trk+1} - the id maps but the value is an '
                         f'index into a list that differs between the '
                         f'machines (--carry-lfo-dest copies it anyway)')
            dropped += 1
            continue
        if pid in PLOCK_MAP_UNCONFIRMED and not allow_unconfirmed:
            notes.append(f'  ~ p-lock skipped: DT param 0x{pid:02x} -> '
                         f'0x{st_id:02x} is inferred, not measured '
                         f'(--plocks-unconfirmed carries it anyway)')
            dropped += 1
            continue
        if not free:
            notes.append(f'  ! p-lock area full, {len(src) - carried} lanes not carried')
            break
        st.write_plock_lane(free.pop(0), st_id, dst_track, vals)
        carried += 1

    notes.append(f'  p-locks: {carried} lanes carried, {dropped} dropped, '
                 f'{len(free)} records still free')
    return notes


def verify(raw: bytes) -> Pattern:
    """Parse our own output back. Catches checksum/length/size mistakes."""
    msgs = split_sysex(raw)
    assert len(msgs) == 1, f'expected 1 message, got {len(msgs)}'
    return Pattern(Message.parse(msgs[0]))


def emit(dt: Pattern, donor_bytes: bytes, donor: Pattern, target: int,
         args) -> tuple[bytes, list[str]]:
    st, notes = convert(dt, donor_bytes, donor, args.track_offset,
                        args.copy_length, args.keep_unmapped,
                        not args.no_conditions)
    if not args.no_plocks:
        notes += transfer_plocks(dt, st, args.track_offset,
                                 args.plocks_unconfirmed,
                                 args.carry_lfo_dest)
    if not args.no_delay:
        notes += transfer_delay(dt, st)
        notes += transfer_reverb(dt, st)
    if not args.no_sound_params:
        notes += transfer_sound_params(dt, st, args.track_offset,
                                       args.carry_lfo_dest)
    raw = st.to_sysex(index=target)
    back = verify(raw)
    ntrig = sum(len(t.trigs) for t in back.tracks())
    src = sum(len(t.trigs) for t in dt.tracks())
    if ntrig != src:
        notes.append(f'  ! trig count changed: {src} in, {ntrig} out')
    notes.insert(0, f'  {dt.slot} "{dt.pattern_name}" {dt.bpm:g} BPM, {src} trigs '
                    f'-> Syntakt {back.slot}, name "{back.pattern_name}", '
                    f'{back.bpm:g} BPM, {ntrig} trigs')
    return raw, notes


def main():
    ap = argparse.ArgumentParser(
        description='Convert Digitakt patterns to Syntakt pattern SysEx, '
                    'using a Syntakt pattern dump as donor.')
    ap.add_argument('--dt', required=True,
                    help='Digitakt SysEx dump: a whole project or single patterns')
    ap.add_argument('--donor', required=True, help='clean single Syntakt pattern .syx')
    ap.add_argument('--slot', help='Digitakt slot to convert, e.g. A05')
    ap.add_argument('--batch', help="comma-separated Digitakt slots, or 'all' "
                                    "for every non-empty pattern")
    ap.add_argument('--same-slot', action='store_true',
                    help='write each pattern to the Syntakt slot it occupies on '
                         'the Digitakt, instead of packing from --target')
    ap.add_argument('--target', default='A01', help='first Syntakt slot to write to')
    ap.add_argument('--out', help='output .syx (single mode)')
    ap.add_argument('--outdir', help='output directory (batch mode)')
    ap.add_argument('--track-offset', type=int, default=0,
                    help='Digitakt block index + offset = Syntakt block index '
                         '(default 0, i.e. DT T1-T8 -> ST T1-T8, the digital engines)')
    ap.add_argument('--carry-lfo-dest', action='store_true',
                    help='copy LFO DEST locks even though the destination lists '
                         'differ between the machines')
    ap.add_argument('--no-delay', action='store_true',
                    help='do not copy the send-effect parameters (delay and '
                         'reverb)')
    ap.add_argument('--no-sound-params', action='store_true',
                    help='do not copy the base page values (FLTR, AMP, LFOs, '
                         'NOTE/VEL/LEN/PROB) - leave the donor sounds untouched')
    ap.add_argument('--no-conditions', action='store_true',
                    help='do not carry trig conditions')
    ap.add_argument('--no-plocks', action='store_true',
                    help='do not carry p-lock lanes')
    ap.add_argument('--plocks-unconfirmed', action='store_true',
                    help='also carry p-lock pairings marked as inferred '
                         '(none at present: every pairing is measured)')
    ap.add_argument('--keep-unmapped', action='store_true',
                    help='leave Syntakt tracks that receive no Digitakt data '
                         'exactly as they are in the donor (default: clear them)')
    ap.add_argument('--copy-length', action='store_true',
                    help='also copy the per-step note length overrides '
                         '(off by default: steps then play the track default '
                         'length)')
    ap.add_argument('--no-patch-index-field', action='store_true',
                    help='do not write the target slot into the in-body '
                         'index byte at 0x5AAB')
    args = ap.parse_args()

    if not args.no_patch_index_field:
        SYNTAKT.index_off = 0x5AAB

    dts = load_patterns(args.dt)
    if not dts:
        raise SystemExit(f'{args.dt} holds no pattern messages')
    if any(p.dev is not DIGITAKT for p in dts.values()):
        raise SystemExit(f'--dt must be a Digitakt dump; {args.dt} holds '
                         f'{next(iter(dts.values())).dev.name} patterns')
    donor = load_donor(args.donor)
    donor_bytes = split_sysex(open(args.donor, 'rb').read())[0]
    print(f'donor: Syntakt {donor.slot} "{donor.pattern_name}" {donor.bpm:g} BPM')

    target0 = parse_slot(args.target)

    if args.batch:
        if not args.outdir:
            raise SystemExit('--batch needs --outdir')
        os.makedirs(args.outdir, exist_ok=True)
        if args.batch.strip().lower() == 'all':
            idxs = [i for i in sorted(dts)
                    if sum(len(t.trigs) for t in dts[i].tracks())]
            print(f'batch: all {len(idxs)} non-empty patterns')
        else:
            idxs = [parse_slot(s) for s in args.batch.split(',') if s.strip()]
        for k, src in enumerate(idxs):
            dt = dts[src]
            tgt = src if args.same_slot else target0 + k
            raw, notes = emit(dt, donor_bytes, donor, tgt, args)
            name = f'{BANKS[tgt//16]}{tgt%16+1:02d}_from_{dt.slot}.syx'
            with open(os.path.join(args.outdir, name), 'wb') as f:
                f.write(raw)
            print('\n'.join(notes))
            print(f'  -> {os.path.join(args.outdir, name)} ({len(raw)} bytes)')
    else:
        if not (args.slot and args.out):
            raise SystemExit('single mode needs --slot and --out')
        if parse_slot(args.slot) not in dts:
            raise SystemExit(f'{args.dt} has no pattern in slot {args.slot}; '
                             f'it holds {", ".join(p.slot for p in dts.values())}')
        dt = dts[parse_slot(args.slot)]
        raw, notes = emit(dt, donor_bytes, donor, target0, args)
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, 'wb') as f:
            f.write(raw)
        print('\n'.join(notes))
        print(f'  -> {args.out} ({len(raw)} bytes)')


if __name__ == '__main__':
    main()
