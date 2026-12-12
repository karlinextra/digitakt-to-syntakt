<#
Capture a large SysEx dump from a MIDI device straight off the Windows
multimedia API.

Why this exists: python-rtmidi's WinMM backend hands over only the first
1024-byte buffer of a SysEx message and never appends the continuation
buffers, so a 36 KB Elektron pattern dump always arrives truncated. That
limit is a compile-time constant inside the extension, so it cannot be
raised from Python. Here we allocate the buffers ourselves, big enough and
numerous enough to hold a whole dump without recycling anything mid-message.

    powershell -ExecutionPolicy Bypass -File recv_winmm.ps1 -Out dumps\A01.syx

Then on the device: SETTINGS -> SYSEX DUMP -> SYSEX SEND, pick what to send,
press YES. Capture stops after -IdleSeconds without new data.
#>
param(
    [Parameter(Mandatory = $true)][string]$Out,
    [string]$PortMatch = 'Elektron',
    [int]$TimeoutSeconds = 300,
    # Digitakt streams SysEx at roughly DIN-MIDI speed: a 31 KB pattern takes
    # about ten seconds. Buffers must therefore be small enough to complete
    # often, otherwise the idle detector cuts the capture mid-message.
    [double]$IdleSeconds = 8,
    [int]$BufferSize = 2048,
    [int]$BufferCount = 256,
    # Capture several dumps in a row. -Out is then used as a template: the
    # number is appended before the extension, e.g. st_cal.syx -> st_cal_01.syx
    [int]$Count = 1
)

$source = @'
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Threading;

public class WinMidiCapture
{
    const int CALLBACK_FUNCTION = 0x00030000;
    const uint MIM_LONGDATA  = 0x3C4;
    const uint MIM_LONGERROR = 0x3C6;

    delegate void MidiInProc(IntPtr hMidiIn, uint wMsg, IntPtr dwInstance,
                             IntPtr dwParam1, IntPtr dwParam2);

    [StructLayout(LayoutKind.Sequential)]
    struct MIDIHDR
    {
        public IntPtr lpData;
        public uint dwBufferLength;
        public uint dwBytesRecorded;
        public IntPtr dwUser;
        public uint dwFlags;
        public IntPtr lpNext;
        public IntPtr reserved;
        public uint dwOffset;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 8)]
        public IntPtr[] dwReserved;
    }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Auto)]
    struct MIDIINCAPS
    {
        public ushort wMid;
        public ushort wPid;
        public uint vDriverVersion;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 32)]
        public string szPname;
        public uint dwSupport;
    }

    [DllImport("winmm.dll")] static extern uint midiInGetNumDevs();
    [DllImport("winmm.dll", CharSet = CharSet.Auto)]
    static extern uint midiInGetDevCaps(UIntPtr id, ref MIDIINCAPS caps, uint size);
    [DllImport("winmm.dll")]
    static extern uint midiInOpen(out IntPtr handle, uint deviceId, MidiInProc proc,
                                  IntPtr instance, int flags);
    [DllImport("winmm.dll")] static extern uint midiInPrepareHeader(IntPtr h, IntPtr hdr, uint size);
    [DllImport("winmm.dll")] static extern uint midiInUnprepareHeader(IntPtr h, IntPtr hdr, uint size);
    [DllImport("winmm.dll")] static extern uint midiInAddBuffer(IntPtr h, IntPtr hdr, uint size);
    [DllImport("winmm.dll")] static extern uint midiInStart(IntPtr h);
    [DllImport("winmm.dll")] static extern uint midiInStop(IntPtr h);
    [DllImport("winmm.dll")] static extern uint midiInReset(IntPtr h);
    [DllImport("winmm.dll")] static extern uint midiInClose(IntPtr h);

    static readonly object sync = new object();
    static List<byte[]> chunks = new List<byte[]>();
    static Queue<int> spent = new Queue<int>();   // buffers to hand back to WinMM
    static long totalBytes;
    static long lastTicks;
    static int longErrors;
    static int longData;
    static MidiInProc keepAlive;   // must outlive the port or the GC eats it

    public static List<string> Ports()
    {
        var res = new List<string>();
        uint n = midiInGetNumDevs();
        for (uint i = 0; i < n; i++)
        {
            var caps = new MIDIINCAPS();
            midiInGetDevCaps((UIntPtr)i, ref caps, (uint)Marshal.SizeOf(typeof(MIDIINCAPS)));
            res.Add(caps.szPname);
        }
        return res;
    }

    // No WinMM calls in here - that is documented as deadlock-prone. We copy the
    // data out and queue the buffer index; the main thread re-adds it. Handing
    // buffers back is what keeps a long SysEx flowing: without it WinMM runs out
    // and reports MIM_LONGERROR partway through the message.
    static void OnMidi(IntPtr h, uint msg, IntPtr inst, IntPtr p1, IntPtr p2)
    {
        if (msg != MIM_LONGDATA && msg != MIM_LONGERROR) return;
        MIDIHDR hdr = (MIDIHDR)Marshal.PtrToStructure(p1, typeof(MIDIHDR));
        int idx = (int)hdr.dwUser;
        int len = (int)hdr.dwBytesRecorded;
        byte[] buf = null;
        if (len > 0)
        {
            buf = new byte[len];
            Marshal.Copy(hdr.lpData, buf, 0, len);
        }
        lock (sync)
        {
            if (msg == MIM_LONGERROR) longErrors++;
            else longData++;
            if (buf != null)
            {
                chunks.Add(buf);
                totalBytes += len;
                lastTicks = DateTime.UtcNow.Ticks;
            }
            spent.Enqueue(idx);
        }
    }

    public static byte[] Capture(string portMatch, int timeoutMs, int idleMs,
                                 int bufSize, int bufCount)
    {
        int deviceId = -1;
        var ports = Ports();
        for (int i = 0; i < ports.Count; i++)
            if (ports[i].IndexOf(portMatch, StringComparison.OrdinalIgnoreCase) >= 0)
            { deviceId = i; break; }
        if (deviceId < 0)
            throw new Exception("no MIDI input matching '" + portMatch + "'; ports: "
                                + string.Join(", ", ports.ToArray()));
        Console.WriteLine("listening on '" + ports[deviceId] + "' with " + bufCount
                          + " buffers of " + bufSize + " bytes");

        lock (sync)
        {
            chunks.Clear(); spent.Clear();
            totalBytes = 0; lastTicks = 0; longErrors = 0; longData = 0;
        }

        keepAlive = new MidiInProc(OnMidi);
        IntPtr handle;
        uint rc = midiInOpen(out handle, (uint)deviceId, keepAlive, IntPtr.Zero,
                             CALLBACK_FUNCTION);
        if (rc != 0) throw new Exception("midiInOpen failed, code " + rc);

        int hdrSize = Marshal.SizeOf(typeof(MIDIHDR));
        var hdrs = new IntPtr[bufCount];
        var datas = new IntPtr[bufCount];
        for (int i = 0; i < bufCount; i++)
        {
            datas[i] = Marshal.AllocHGlobal(bufSize);
            var hdr = new MIDIHDR();
            hdr.lpData = datas[i];
            hdr.dwBufferLength = (uint)bufSize;
            hdr.dwUser = (IntPtr)i;          // so the callback knows which buffer
            hdr.dwReserved = new IntPtr[8];
            hdrs[i] = Marshal.AllocHGlobal(hdrSize);
            Marshal.StructureToPtr(hdr, hdrs[i], false);
            rc = midiInPrepareHeader(handle, hdrs[i], (uint)hdrSize);
            if (rc != 0) throw new Exception("midiInPrepareHeader failed, code " + rc);
            rc = midiInAddBuffer(handle, hdrs[i], (uint)hdrSize);
            if (rc != 0) throw new Exception("midiInAddBuffer failed, code " + rc);
        }

        midiInStart(handle);

        long start = DateTime.UtcNow.Ticks;
        long reported = 0;
        while (true)
        {
            // hand spent buffers back to WinMM so a long message keeps flowing
            while (true)
            {
                int idx;
                lock (sync)
                {
                    if (spent.Count == 0) break;
                    idx = spent.Dequeue();
                }
                midiInAddBuffer(handle, hdrs[idx], (uint)hdrSize);
            }

            Thread.Sleep(5);
            long last, total;
            lock (sync) { last = lastTicks; total = totalBytes; }
            if (total - reported >= 4096)
            {
                Console.WriteLine("  " + total + " bytes so far");
                reported = total;
            }
            long now = DateTime.UtcNow.Ticks;
            if (last == 0)
            {
                if ((now - start) / TimeSpan.TicksPerMillisecond > timeoutMs) break;
            }
            else if ((now - last) / TimeSpan.TicksPerMillisecond > idleMs) break;
        }

        midiInStop(handle);
        midiInReset(handle);
        for (int i = 0; i < bufCount; i++)
        {
            midiInUnprepareHeader(handle, hdrs[i], (uint)hdrSize);
            Marshal.FreeHGlobal(hdrs[i]);
            Marshal.FreeHGlobal(datas[i]);
        }
        midiInClose(handle);
        keepAlive = null;

        lock (sync)
        {
            Console.WriteLine("  " + longData + " buffers received"
                              + (longErrors > 0 ? ", " + longErrors + " MIM_LONGERROR" : ""));
            var all = new List<byte>();
            foreach (var c in chunks) all.AddRange(c);
            return all.ToArray();
        }
    }
}
'@

Add-Type -TypeDefinition $source -Language CSharp

Write-Output "MIDI inputs: $([WinMidiCapture]::Ports() -join ', ')"

$dir = [System.IO.Path]::GetDirectoryName([System.IO.Path]::GetFullPath($Out))
if ($dir -and -not (Test-Path $dir)) { New-Item -ItemType Directory -Force $dir | Out-Null }

$stem = [System.IO.Path]::GetFileNameWithoutExtension($Out)
$ext = [System.IO.Path]::GetExtension($Out)
if (-not $ext) { $ext = '.syx' }

$failed = 0
for ($i = 1; $i -le $Count; $i++) {
    if ($Count -gt 1) {
        Write-Output ""
        Write-Output "=== capture $i of $Count - press SYSEX SEND on the device ==="
    }
    $bytes = [WinMidiCapture]::Capture($PortMatch, $TimeoutSeconds * 1000,
                                       [int]($IdleSeconds * 1000), $BufferSize, $BufferCount)
    if ($bytes.Length -eq 0) {
        Write-Output "nothing received. Check PORT CONFIG -> OUT PORT on the device, and that SYSEX SEND was confirmed with YES."
        $failed++
        continue
    }
    if ($Count -gt 1) {
        $path = Join-Path $dir ("{0}_{1:d2}{2}" -f $stem, $i, $ext)
    } else {
        $path = [System.IO.Path]::GetFullPath($Out)
    }
    [System.IO.File]::WriteAllBytes($path, $bytes)
    Write-Output "wrote $path : $($bytes.Length) bytes"

    # hand off to the Python validator, which knows the Elektron framing
    $python = 'python'
    if (Get-Command py -ErrorAction SilentlyContinue) { $python = 'py' }
    Push-Location $PSScriptRoot
    & $python -u validate.py $path
    if ($LASTEXITCODE -ne 0) { $failed++ }
    Pop-Location
}

if ($failed) { Write-Output "`n$failed of $Count captures had problems"; exit 1 }
Write-Output "`nall $Count captures valid"
exit 0
