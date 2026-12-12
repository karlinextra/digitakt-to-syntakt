"""Validate a captured Elektron SysEx file and describe what is in it.

    python validate.py dumps/A01.syx
"""
import sys

from elektron import split_sysex, Message, check_clean, BY_DEV, BANKS


def main(path: str) -> int:
    raw = open(path, 'rb').read()
    print(f'{path}: {len(raw)} bytes')

    bad = check_clean(raw)
    if bad:
        print(f'!! {len(bad)} bytes cannot occur inside SysEx '
              f'(first at 0x{bad[0][0]:x} = 0x{bad[0][1]:02x}). Capture is damaged.')
        return 1
    if raw[:1] != b'\xf0':
        print('!! does not start with F0')
        return 1
    if raw[-1:] != b'\xf7':
        print(f'!! does not end with F7 (last byte 0x{raw[-1]:02x}) - truncated capture')
        return 1

    try:
        msgs = split_sysex(raw)
    except ValueError as e:
        print(f'!! {e}')
        return 1

    ok = 0
    for m in msgs:
        try:
            msg = Message.parse(m)
        except ValueError as e:
            print(f'!! message at index byte 0x{m[9]:02x} failed validation: {e}')
            continue
        dev = BY_DEV.get(msg.dev)
        devname = dev.name if dev else f'unknown device 0x{msg.dev:02x}'
        slot = f'{BANKS[msg.index // 16]}{msg.index % 16 + 1:02d}'
        extra = ''
        if dev and msg.cmd == 0x50 and len(msg.data) == dev.pattern_size:
            name = bytes(msg.data[dev.name_off:dev.name_off + 18]).split(b'\x00')[0]
            bpm = int.from_bytes(msg.data[dev.tempo_off:dev.tempo_off + 2], 'big') / 120
            extra = f'  name={name.decode("ascii", "replace")!r} {bpm:g} BPM'
        print(f'  ok  {devname}  cmd=0x{msg.cmd:02x}  index=0x{msg.index:02x} ({slot})  '
              f'{len(m)} wire / {len(msg.data)} decoded{extra}')
        ok += 1

    print(f'{ok}/{len(msgs)} messages valid (checksum and length verified)')
    return 0 if ok == len(msgs) else 1


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    sys.exit(main(sys.argv[1]))
