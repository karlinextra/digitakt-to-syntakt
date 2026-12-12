"""Send an Elektron SysEx file to a device over MIDI.

Transfer only moves projects, samples and sounds - it will not send raw SysEx,
so pattern dumps have to go out over a plain MIDI port.

    python send.py --list
    python send.py --file out/A01.syx            # dry run, prints what it would do
    python send.py --file out/A01.syx --yes      # actually sends
    python send.py --dir out --yes               # every .syx in a folder

Needs mido and python-rtmidi (pip install -r requirements.txt).

Nothing is transmitted unless --yes is given.

On the device first check SETTINGS -> MIDI CONFIG -> PORT CONFIG:
INPUT FROM must include the port you are sending on (USB or MIDI).
"""
from __future__ import annotations

import argparse, glob, os, sys, time

try:
    import mido
except ImportError:
    raise SystemExit('send.py needs mido and python-rtmidi:\n'
                     '    pip install -r requirements.txt')

from elektron import split_sysex, Message, check_clean, BY_DEV, BANKS


def list_ports():
    print('MIDI outputs:')
    for n in mido.get_output_names():
        print(f'  {n!r}')
    print('MIDI inputs:')
    for n in mido.get_input_names():
        print(f'  {n!r}')


def pick_port(requested: str | None) -> str:
    names = mido.get_output_names()
    if requested:
        exact = [n for n in names if n == requested]
        if exact:
            return exact[0]
        partial = [n for n in names if requested.lower() in n.lower()]
        if len(partial) == 1:
            return partial[0]
        raise SystemExit(f'port {requested!r} matched {len(partial)} outputs: {partial}')
    guess = [n for n in names if 'elektron' in n.lower()]
    if len(guess) == 1:
        print(f'auto-selected output port {guess[0]!r}')
        return guess[0]
    raise SystemExit(f'specify --port; outputs are {names}')


def describe(raw: bytes) -> list[str]:
    out = []
    for m in split_sysex(raw):
        msg = Message.parse(m)
        dev = BY_DEV.get(msg.dev)
        devname = dev.name if dev else f'unknown device 0x{msg.dev:02x}'
        slot = f'{BANKS[msg.index // 16]}{msg.index % 16 + 1:02d}'
        out.append(f'  {devname}  cmd=0x{msg.cmd:02x}  index=0x{msg.index:02x} ({slot})  '
                   f'{len(m)} bytes on the wire, {len(msg.data)} decoded')
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--file', help='one .syx to send')
    ap.add_argument('--dir', help='send every .syx in this directory, in name order')
    ap.add_argument('--port')
    ap.add_argument('--list', action='store_true')
    ap.add_argument('--yes', action='store_true', help='actually transmit')
    ap.add_argument('--delay', type=float, default=0.5,
                    help='seconds to wait between messages (default 0.5)')
    args = ap.parse_args()

    if args.list or not (args.file or args.dir):
        list_ports()
        if not (args.file or args.dir):
            return

    paths = ([args.file] if args.file
             else sorted(glob.glob(os.path.join(args.dir, '*.syx'))))
    if not paths:
        raise SystemExit('nothing to send')

    # Read and check everything up front. A damaged file should stop the run
    # before a single byte reaches the device, not halfway through a bank.
    msgs = []
    for path in paths:
        raw = open(path, 'rb').read()
        bad = check_clean(raw)
        if bad:
            raise SystemExit(
                f'{path} contains {len(bad)} bytes that cannot occur inside '
                f'SysEx (first at 0x{bad[0][0]:x}). Refusing to send anything.')
        for m in split_sysex(raw):
            msgs.append((path, m))

    total = sum(len(m) for _p, m in msgs)
    print(f'{len(paths)} file(s), {len(msgs)} message(s), {total} bytes')
    if len(paths) == 1:
        for line in describe(open(paths[0], 'rb').read()):
            print(line)
    else:
        slots = [Message.parse(m).index for _p, m in msgs]
        span = f'{BANKS[min(slots)//16]}{min(slots)%16+1:02d}'
        span += f' .. {BANKS[max(slots)//16]}{max(slots)%16+1:02d}'
        print(f'  target slots span {span}')
    print()
    print('This OVERWRITES those pattern slots on the device.')

    if not args.yes:
        print('Dry run. Re-run with --yes to transmit.')
        return

    port_name = pick_port(args.port)
    with mido.open_output(port_name) as port:
        for i, (path, m) in enumerate(msgs, 1):
            port.send(mido.Message('sysex', data=list(m[1:-1])))
            print(f'  sent {i}/{len(msgs)}  {os.path.basename(path)} '
                  f'({len(m)} bytes)', flush=True)
            if i < len(msgs):
                time.sleep(args.delay)
    print('done.')
    print('To verify: dump a slot back from the device (recv_winmm.ps1 on '
          'Windows) and compare with roundtrip.py.')


if __name__ == '__main__':
    main()
