"""Self-checks that need no hardware.

    python -m unittest discover -s tests -v

The calibration dumps in calibration/ were made on both machines with the same
settings dialled in: the same trig conditions, the same encoder values on the
same pages. So converting a Digitakt calibration pattern must reproduce what
the Syntakt itself stored for the matching Syntakt calibration pattern. That
is what most of these tests assert.
"""
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from elektron import (DIGITAKT, SYNTAKT, Message, dec7, enc7,  # noqa: E402
                      load_patterns, split_sysex)

CAL = os.path.join(ROOT, 'calibration')
DONOR = os.path.join(ROOT, 'examples', 'syntakt_donor_init.syx')
DT_FILES = ['dtcal_01', 'dt2_01', 'dt3_01', 'dtbase_01', 'dtbase_02']
ST_FILES = ['cal_01', 'cal2_01', 'st3_01', 'st_amp_ahd_01', 'st_fltr2_01',
            'stbase_01']


def read(path):
    with open(path, 'rb') as f:
        return f.read()


def slot(name):
    return 'ABCDEFGH'.index(name[0]) * 16 + int(name[1:]) - 1


def st_cal(fname, name):
    return load_patterns(os.path.join(CAL, 'syntakt', fname + '.syx'))[slot(name)]


def convert(dt_file, dt_slot, *flags):
    """Run inject.py the way a user would and load what it wrote."""
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, 'out.syx')
        run = subprocess.run(
            [sys.executable, os.path.join(ROOT, 'inject.py'),
             '--dt', os.path.join(CAL, 'digitakt', dt_file + '.syx'),
             '--donor', DONOR, '--slot', dt_slot, '--target', 'A01',
             '--out', out, *flags],
            capture_output=True, text=True)
        if run.returncode:
            raise AssertionError(run.stdout + run.stderr)
        check = subprocess.run(
            [sys.executable, os.path.join(ROOT, 'diffcheck.py'), DONOR, out],
            capture_output=True, text=True)
        if check.returncode:
            raise AssertionError('diffcheck: ' + check.stdout + check.stderr)
        return load_patterns(out)[0], run.stdout


def lanes(p):
    """{param id: {step: value}} for track 1, value = high byte"""
    return {pid: {s: v >> 8 for s, v in vals.items()}
            for _r, pid, trk, vals in p.plock_lanes() if trk == 0}


class Codec(unittest.TestCase):
    def test_roundtrip_with_high_bytes(self):
        # ASCII survives a codec with the bit order reversed; bytes >= 0x80
        # do not, so those are the ones worth testing
        data = bytes(range(256)) * 3 + b'\xbe\xef\xba\xce\xff\x80'
        self.assertEqual(dec7(enc7(data)), data)
        self.assertTrue(all(b < 0x80 for b in enc7(data)))

    def test_bit_order(self):
        # bit (6 - k) of the leading byte is the MSB of data byte k
        self.assertEqual(enc7(b'\x80\x00\x00\x00\x00\x00\x00'),
                         b'\x40\x00\x00\x00\x00\x00\x00\x00')
        self.assertEqual(enc7(b'\x00\x00\x00\x00\x00\x00\x81'),
                         b'\x01\x00\x00\x00\x00\x00\x00\x01')


class Dumps(unittest.TestCase):
    def test_every_dump_parses_and_rebuilds_byte_for_byte(self):
        count = 0
        for sub, names, dev in (('digitakt', DT_FILES, DIGITAKT),
                                ('syntakt', ST_FILES, SYNTAKT)):
            for name in names:
                raw = read(os.path.join(CAL, sub, name + '.syx'))
                for m in split_sysex(raw):
                    msg = Message.parse(m)      # checks checksum and length
                    self.assertEqual(msg.dev, dev.dev_id)
                    self.assertEqual(len(msg.data), dev.pattern_size)
                    self.assertEqual(msg.build(), m)
                    count += 1
        self.assertEqual(count, 25 + 29)

    def test_wire_sizes(self):
        raw = read(DONOR)
        self.assertEqual(len(raw), 36294)
        self.assertEqual(len(Message.parse(raw).data), 31744)


class Conversion(unittest.TestCase):
    def test_trig_conditions_match_what_syntakt_stored(self):
        # Digitakt B01 and Syntakt B03: sixteen trigs, the same sixteen
        # conditions picked from each machine's own list
        got, _ = convert('dt3_01', 'B01')
        want = st_cal('st3_01', 'B03')
        self.assertEqual([s.condition for s in got.track(0).steps],
                         [s.condition for s in want.track(0).steps])
        self.assertEqual(len(got.track(0).trigs), 16)

    def test_filter_page_locks(self):
        # both machines: FLTR page locked 10, 20 ... 80 in encoder order
        got, log = convert('dt2_01', 'A06')
        want = lanes(st_cal('st3_01', 'B01'))
        type_id = 0x1E                      # filter TYPE: dropped on purpose
        self.assertIn('FLTR TYPE', log)
        self.assertEqual(set(lanes(got)), set(want) - {type_id})
        for pid, value in ((0x20, 10), (0x21, 20), (0x22, 30), (0x23, 40),
                           (0x1C, 50), (0x1D, 60)):
            self.assertEqual(lanes(got)[pid], {0: value})
            self.assertEqual(want[pid], {0: value})

    def test_amp_page_locks(self):
        # Digitakt A07: ATK HOLD DEC OVERDRIVE DEL REV PAN VOL = 10 ... 80
        # Syntakt B06 (AHD mode): ATK HOLD DEC DEL REV PAN VOL = 10 ... 70
        got, log = convert('dt2_01', 'A07')
        want = lanes(st_cal('st_amp_ahd_01', 'B06'))
        self.assertIn('OVERDRIVE', log)
        ahd_switch = 0x31
        self.assertEqual(set(lanes(got)), set(want) - {ahd_switch})
        self.assertEqual(lanes(got)[0x27], {0: 10})     # ATK
        self.assertEqual(lanes(got)[0x29], {0: 30})     # DEC
        self.assertEqual(lanes(got)[0x2C], {0: 50})     # DEL send, not 40
        self.assertEqual(lanes(got)[0x2F], {0: 80})     # VOL

    def test_second_filter_page_locks(self):
        got, _ = convert('dt2_01', 'A10')
        # DELAY, BASE, WIDTH carry over; SRR and PRE/POST are Digitakt-only
        self.assertEqual(lanes(got), {0x1F: {0: 10}, 0x24: {0: 30},
                                      0x25: {0: 40}})

    def test_reverb_matches_what_syntakt_stored(self):
        # both machines: reverb page dialled 10, 20 ... in encoder order
        got, _ = convert('dt3_01', 'B02')
        want = st_cal('st3_01', 'B04')
        o = SYNTAKT.fx_off
        # the high byte is the value on the display; the low byte is a
        # fraction the encoders leave wherever they stopped
        self.assertEqual([got.data[o + 2 * i] for i in range(9, 16)],
                         [want.data[o + 2 * i] for i in range(9, 16)])
        self.assertEqual([got.data[o + 2 * i] for i in range(9, 16)],
                         [10, 19, 30, 40, 50, 60, 80])

    def test_delay_defaults_are_shared(self):
        got, log = convert('dt3_01', 'B01')
        o = SYNTAKT.fx_off
        self.assertEqual([got.data[o + 2 * i] for i in range(8)],
                         [23, 0, 64, 32, 32, 96, 0, 110])
        self.assertIn('delay: same as the donor', log)

    def test_target_slot_is_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(
                [sys.executable, os.path.join(ROOT, 'inject.py'),
                 '--dt', os.path.join(CAL, 'digitakt', 'dt3_01.syx'),
                 '--donor', DONOR, '--batch', 'B01,B02', '--target', 'C03',
                 '--outdir', tmp], check=True, capture_output=True)
            self.assertEqual(sorted(os.listdir(tmp)),
                             ['C03_from_B01.syx', 'C04_from_B02.syx'])
            p = load_patterns(os.path.join(tmp, 'C04_from_B02.syx'))
            self.assertEqual(list(p), [slot('C04')])
            self.assertEqual(p[slot('C04')].data[SYNTAKT.index_off],
                             slot('C04'))

    def test_minimal_conversion_touches_nothing_else(self):
        # with everything optional switched off, an empty Digitakt pattern
        # leaves the donor exactly as it was apart from name, tempo and index
        got, _ = convert('dtcal_01', 'A01', '--no-plocks', '--no-delay',
                         '--no-sound-params', '--keep-unmapped')
        donor = load_patterns(DONOR)[0]
        diff = [o for o in range(SYNTAKT.pattern_size)
                if got.data[o] != donor.data[o]]
        name = range(SYNTAKT.name_off, SYNTAKT.name_off + 18)
        self.assertTrue(all(o in name for o in diff), diff)


if __name__ == '__main__':
    unittest.main()
