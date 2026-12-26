# Read the current Windows GSMTC media session (read-only) and print JSON:
#   {"title":"...","artist":"..."}   when a current session exposes metadata
#   {}                               otherwise (no session or no title/artist)
# The manager's current session is reported whether it is playing or paused.
# -Cover <path> optionally saves the session thumbnail to that file (overwrite);
# it is best-effort and never affects the metadata JSON or playback.
# No playback controls are called, nothing is installed, no metadata is invented.
# Run on Windows PowerShell 5.1; if script execution is restricted, invoke with
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\nowplaying.ps1 [-Cover <path>]
[CmdletBinding()]
param([string]$Cover)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$result = [ordered]@{}

try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime

    # Windows PowerShell 5.1 cannot late-bind WinRT interface results (they surface as
    # untyped __ComObject). These two small ABI calls read the thumbnail stream:
    # IInputStream::ReadAsync (vtable slot 6, after IInspectable) and the bytes out of
    # the returned IBuffer via IBufferByteAccess (slot 3).
    if (-not ('MiniGsmTcThumbAbi' -as [type])) {
        Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class MiniGsmTcThumbAbi {
    delegate int ReadAsyncFn(IntPtr self, IntPtr buffer, uint count, int options, out IntPtr op);
    delegate int LenFn(IntPtr self, out uint len);
    delegate int ByteAccessFn(IntPtr self, out IntPtr data);
    static IntPtr Qi(object o, Guid g) {
        IntPtr unk = Marshal.GetIUnknownForObject(o);
        IntPtr p;
        int hr = Marshal.QueryInterface(unk, ref g, out p);
        Marshal.Release(unk);
        if (hr != 0) throw new COMException("QueryInterface " + g + " hr=" + hr, hr);
        return p;
    }
    public static object ReadAsync(object stream, string streamIid, object buffer, string bufferIid, uint count, int options) {
        IntPtr s = Qi(stream, new Guid(streamIid));
        IntPtr b = IntPtr.Zero, op = IntPtr.Zero;
        try {
            b = Qi(buffer, new Guid(bufferIid));
            IntPtr vt = Marshal.ReadIntPtr(s);
            var fn = Marshal.GetDelegateForFunctionPointer<ReadAsyncFn>(Marshal.ReadIntPtr(vt, 6 * IntPtr.Size));
            int hr = fn(s, b, count, options, out op);
            if (hr != 0) throw new COMException("ReadAsync hr=" + hr, hr);
            object r = Marshal.GetObjectForIUnknown(op);
            Marshal.Release(op);
            op = IntPtr.Zero;
            return r;
        } finally {
            if (b != IntPtr.Zero) Marshal.Release(b);
            Marshal.Release(s);
        }
    }
    public static byte[] ReadBuffer(object buffer, string bufferIid, string byteAccessIid) {
        IntPtr b = Qi(buffer, new Guid(bufferIid));
        IntPtr ba = IntPtr.Zero;
        try {
            var lenFn = Marshal.GetDelegateForFunctionPointer<LenFn>(Marshal.ReadIntPtr(Marshal.ReadIntPtr(b), 7 * IntPtr.Size));
            uint len;
            int hr = lenFn(b, out len);
            if (hr != 0) throw new COMException("IBuffer.Length hr=" + hr, hr);
            if (len == 0) return new byte[0];
            ba = Qi(buffer, new Guid(byteAccessIid));
            var fn = Marshal.GetDelegateForFunctionPointer<ByteAccessFn>(Marshal.ReadIntPtr(Marshal.ReadIntPtr(ba), 3 * IntPtr.Size));
            IntPtr data;
            hr = fn(ba, out data);
            if (hr != 0) throw new COMException("IBufferByteAccess.Buffer hr=" + hr, hr);
            byte[] arr = new byte[len];
            Marshal.Copy(data, arr, 0, (int)len);
            return arr;
        } finally {
            if (ba != IntPtr.Zero) Marshal.Release(ba);
            Marshal.Release(b);
        }
    }
}
'@
    }

    # Locate AsTask overloads for IAsyncOperation<T> and IAsyncOperationWithProgress<T,P>.
    $asTask1 = $null
    $asTask2 = $null
    foreach ($m in [System.WindowsRuntimeSystemExtensions].GetMethods()) {
        if ($m.Name -ne 'AsTask' -or -not $m.IsGenericMethodDefinition) { continue }
        $p = $m.GetParameters()
        if ($p.Count -eq 1 -and $p[0].ParameterType.Name -eq 'IAsyncOperation`1' -and $m.GetGenericArguments().Count -eq 1) { $asTask1 = $m }
        if ($p.Count -eq 1 -and $p[0].ParameterType.Name -eq 'IAsyncOperationWithProgress`2' -and $m.GetGenericArguments().Count -eq 2) { $asTask2 = $m }
    }
    if ($null -eq $asTask1 -or $null -eq $asTask2) { throw 'AsTask not available' }

    function Wait-WinRt($op, [Type]$type) {
        $task = $asTask1.MakeGenericMethod($type).Invoke($null, @($op))
        [void]$task.Wait(-1)
        $task.Result
    }
    function Wait-WinRtProgress($op, [Type]$type, [Type]$progressType) {
        $task = $asTask2.MakeGenericMethod($type, $progressType).Invoke($null, @($op))
        [void]$task.Wait(-1)
        $task.Result
    }

    $managerType = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType = WindowsRuntime]
    $propsType = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties, Windows.Media.Control, ContentType = WindowsRuntime]
    $streamType = [Windows.Storage.Streams.IRandomAccessStreamWithContentType, Windows.Storage.Streams, ContentType = WindowsRuntime]
    $inputType = [Windows.Storage.Streams.IInputStream, Windows.Storage.Streams, ContentType = WindowsRuntime]
    $bufferType = [Windows.Storage.Streams.IBuffer, Windows.Storage.Streams, ContentType = WindowsRuntime]
    $cryptoType = [Windows.Security.Cryptography.CryptographicBuffer, Windows.Security.Cryptography, ContentType = WindowsRuntime]

    $manager = Wait-WinRt ($managerType::RequestAsync()) $managerType
    $session = if ($manager) { $manager.GetCurrentSession() } else { $null }

    if ($session) {
        $props = Wait-WinRt ($session.TryGetMediaPropertiesAsync()) $propsType
        if ($props) {
            $title = [string]$props.Title
            $artist = [string]$props.Artist
            if ($title.Length -gt 0 -or $artist.Length -gt 0) {
                $result['title'] = $title
                $result['artist'] = $artist
            }

            if ($Cover) {
                try {
                    $thumbnail = $props.Thumbnail
                    if ($thumbnail) {
                        $stream = Wait-WinRt ($thumbnail.OpenReadAsync()) $streamType
                        if ($stream) {
                            $inputIid = $inputType.GUID.ToString()
                            $bufferIid = $bufferType.GUID.ToString()
                            $byteAccessIid = '905a0fef-bc53-11df-8c49-001e4fc686da' # IBufferByteAccess

                            # Reuse one chunk buffer and append until the stream reports 0 bytes.
                            $chunk = 65536
                            $buffer = $cryptoType::CreateFromByteArray((New-Object byte[] $chunk))
                            $collector = New-Object System.IO.MemoryStream
                            try {
                                for ($i = 0; $i -lt 4096; $i++) {
                                    $op = [MiniGsmTcThumbAbi]::ReadAsync($stream, $inputIid, $buffer, $bufferIid, [uint32]$chunk, 1)
                                    $outBuffer = Wait-WinRtProgress $op $bufferType ([uint32])
                                    $bytes = [MiniGsmTcThumbAbi]::ReadBuffer($outBuffer, $bufferIid, $byteAccessIid)
                                    if ($bytes.Length -eq 0) { break }
                                    $collector.Write($bytes, 0, $bytes.Length)
                                }
                                $image = $collector.ToArray()
                            } finally {
                                $collector.Dispose()
                            }

                            if ($image.Length -gt 0) {
                                $full = [System.IO.Path]::GetFullPath($Cover)
                                $directory = [System.IO.Path]::GetDirectoryName($full)
                                if ($directory -and -not [System.IO.Directory]::Exists($directory)) {
                                    [void][System.IO.Directory]::CreateDirectory($directory)
                                }
                                $tmp = "$full.$PID.tmp"
                                try {
                                    [System.IO.File]::WriteAllBytes($tmp, $image)
                                    Move-Item -LiteralPath $tmp -Destination $full -Force
                                } catch {
                                    if ([System.IO.File]::Exists($tmp)) {
                                        try { [System.IO.File]::Delete($tmp) } catch {}
                                    }
                                    throw
                                }
                            }
                        }
                    }
                } catch {
                    # Thumbnail is optional; metadata output must still succeed.
                }
            }
        }
    }
} catch {
    $result = [ordered]@{}
}

# Emit JSON as UTF-8 even when the console code page is not UTF-8.
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch {}

if ($result.Count -eq 0) {
    '{}'
} else {
    $result | ConvertTo-Json -Compress
}
