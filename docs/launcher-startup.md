# Checking Windows launcher startup

An offline launch can fail before the first game frame even when all files
are present. In one run another process already had the chosen TCP port.
The local server logged its intended address, then failed to bind with
Windows error 10048. A log message naming the address was too early to
signal readiness.

## What to measure

Start one monotonic clock before creating the server. Record when both
loopback transports are ready, when the loader starts, when it first
attempts presentation, and what appears on screen. Report a missing
milestone as missing. An exit code of zero after a timed capture does
not prove that the title screen appeared.

One local comparison using the same optimized loader gave these estimates
from launcher start to first presentation attempt.

| Launch settings | Seconds |
| --- | --- |
| Two-second minimum wait and trace logging | 14.2 |
| Server readiness signal and normal logging | 8.0, 9.1 |

These are repeat starts, with one reference run. The two settings changed
together and machine load varied. The figures cannot isolate the effect of
either change or predict a fresh launch. Captures reached the configuration
update screen and showed error 1028 before the title. Treat that as a
separate failure from the port conflict. Keep failed runs in the record,
including starts with no frame.

## Reproduce the port check without the game

Run this block in Windows PowerShell. It temporarily binds IPv4 loopback
sockets. It never listens, sends packets or opens game files. Each case
holds one transport busy, checks that the other port supports **both**
transports, then checks that the temporary pair was released.

```powershell
$ErrorActionPreference = 'Stop'
function Open-LocalSocket($type, $protocol, [int]$port) {
    $socket = [Net.Sockets.Socket]::new('InterNetwork', $type, $protocol)
    try {
        $socket.ExclusiveAddressUse = $true
        $socket.Bind([Net.IPEndPoint]::new([Net.IPAddress]::Loopback, $port))
        return $socket
    } catch {
        $socket.Dispose()
        throw
    }
}

function Test-LocalPair([int]$preferred) {
    for ($i = 0; $i -lt 8; $i++) {
        $tcp = $udp = $null
        try {
            $tcp = Open-LocalSocket Stream Tcp $preferred
            $port = $tcp.LocalEndPoint.Port
            $udp = Open-LocalSocket Dgram Udp $port
            return $port
        } catch [Net.Sockets.SocketException] {
            if ($_.Exception.SocketErrorCode -ne 'AddressAlreadyInUse') { throw }
            $preferred = 0
        } finally {
            if ($udp) { $udp.Dispose() }
            if ($tcp) { $tcp.Dispose() }
        }
    }
    throw 'No free loopback pair'
}

foreach ($protocol in 'Tcp', 'Udp') {
    $type = if ($protocol -eq 'Tcp') { 'Stream' } else { 'Dgram' }
    $busy = Open-LocalSocket $type $protocol 0
    try {
        $preferred = $busy.LocalEndPoint.Port
        $fallback = Test-LocalPair $preferred
        if (!$fallback -or $fallback -eq $preferred) { throw 'Fallback failed' }
        if ((Test-LocalPair $fallback) -ne $fallback) { throw 'Socket leaked' }
        Write-Output "$protocol conflict and cleanup passed"
    } finally {
        $busy.Dispose()
    }
}
```

Expect a pass line for TCP and one for UDP. This is a synthetic check of
the selection algorithm. The returned port is no longer reserved. If
another process claims it before the server binds, handle the bind error
and withhold readiness. Do not interrupt the existing owner. Pass the same
selected port to the server and loader, and verify both child processes
exit after the test.
