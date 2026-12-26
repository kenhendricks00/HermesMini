# Windows PowerShell 5.1. Default is read-only. -Apply saves one baseline; -Rollback restores it.
[CmdletBinding(DefaultParameterSetName='Preview')]
param([Parameter(ParameterSetName='Apply',Mandatory)][switch]$Apply,
      [Parameter(ParameterSetName='Rollback',Mandatory)][switch]$Rollback,
      [Parameter(ParameterSetName='Preview')][switch]$DryRun)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
if ([Environment]::OSVersion.Version.Build -lt 22000) { throw 'Windows 11 required.' }
$backup=Join-Path $env:LOCALAPPDATA 'HermesMini-route-v2.json'
$package=Get-AppxPackage -Name NousResearch.HermesBundled
$exe=Join-Path $package.InstallLocation 'app\Hermes Agent.exe'
$session=(Get-Process -Id $PID).SessionId
$apps=@(Get-Process -Name 'Hermes Agent' | Where-Object { $_.SessionId -eq $session -and $_.Path -eq $exe } | Sort-Object StartTime)
$audioIds=@(Get-CimInstance Win32_Process -Filter "Name='Hermes Agent.exe'" | Where-Object { $_.CommandLine -like '*--utility-sub-type=audio.mojom.AudioService*' } | Select-Object -ExpandProperty ProcessId)
$apps=@($apps | Where-Object { $_.Id -in $audioIds })
if ($apps.Count -ne 1) { throw 'Start Hermes Agent.exe in this session first.' }
# Pin process handles until verification; reject exits and never use PID zero.
foreach ($app in $apps) { $null=$app.Handle }
$names='Speakers (Divoom Audio)','Microphone (Divoom Audio)'
$classes='e6327cad-dcec-4949-ae8a-991e976a79d2','2eef81be-33fa-4800-9670-1cd474972c3f'
$roles='Console','Multimedia','Communications'
$prefix='\\?\SWD#MMDEVAPI#'
$targets=@()
if (!$Rollback) {
    $devices=Get-PnpDevice -Class AudioEndpoint -PresentOnly
    $usb=$null
    foreach ($f in 0,1) {
        $d=@($devices | Where-Object { $_.FriendlyName -eq $names[$f] -and $_.Status -eq 'OK' })
        if ($d.Count -ne 1) { throw "Expected one active $($names[$f])" }
        $parent=($d[0] | Get-PnpDeviceProperty -KeyName DEVPKEY_Device_Parent).Data
        if ($parent -notlike 'USB\*' -or ($usb -and $parent -ne $usb)) { throw 'Expected one USB audio pair.' }
        $usb=$parent
        $id=$d[0].InstanceId.Split('\')[-1].ToLowerInvariant()
        if (!$id.StartsWith("{0.0.$f.00000000}.")) { throw 'Incorrect endpoint flow.' }
        $targets+=$prefix+$id+'#{'+$classes[$f]+'}'
        Write-Output "USB $($names[$f]): $id"
    }
}
if (!('MiniEndpointPolicy' -as [type])) {
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public sealed class MiniEndpointPolicy : IDisposable {
    [DllImport("combase.dll",CharSet=CharSet.Unicode,ExactSpelling=true)] static extern int WindowsCreateString(string s,int length,out IntPtr str);
    [DllImport("combase.dll")] static extern int WindowsDeleteString(IntPtr str);
    [DllImport("combase.dll")] static extern IntPtr WindowsGetStringRawBuffer(IntPtr str,out int length);
    [DllImport("combase.dll")] static extern int RoGetActivationFactory(IntPtr name,ref Guid guid,out IntPtr factory);
    delegate int Getter(IntPtr self,uint pid,int flow,int role,out IntPtr endpoint);
    delegate int Setter(IntPtr self,uint pid,int flow,int role,IntPtr endpoint);
    IntPtr factory;
    static IntPtr H(string s) {
        if(String.IsNullOrEmpty(s)) return IntPtr.Zero;
        IntPtr h; Marshal.ThrowExceptionForHR(WindowsCreateString(s,s.Length,out h)); return h;
    }
    public MiniEndpointPolicy() {
        Guid iid=new Guid("ab3d4648-e242-459f-b02f-541c70306324");
        IntPtr name=H("Windows.Media.Internal.AudioPolicyConfig");
        try { Marshal.ThrowExceptionForHR(RoGetActivationFactory(name,ref iid,out factory)); }
        finally { WindowsDeleteString(name); }
    }
    // Windows 11 IInspectable (6 entries) + 19 policy methods precede Set/GetPersistedDefaultAudioEndpoint.
    Delegate Method(int slot,Type type) {
        return Marshal.GetDelegateForFunctionPointer(Marshal.ReadIntPtr(Marshal.ReadIntPtr(factory),slot*IntPtr.Size),type);
    }
    public string Read(uint pid,int flow,int role) {
        IntPtr h=IntPtr.Zero;
        try {
            int hr=((Getter)Method(26,typeof(Getter)))(factory,pid,flow,role,out h);
            if(hr==unchecked((int)0x80070490)) return ""; // ERROR_NOT_FOUND
            Marshal.ThrowExceptionForHR(hr);
            if(h==IntPtr.Zero) return "";
            int n; IntPtr p=WindowsGetStringRawBuffer(h,out n); return Marshal.PtrToStringUni(p,n);
        } finally { WindowsDeleteString(h); }
    }
    public void Write(uint pid,int flow,int role,string endpoint) {
        if(pid==0) throw new ArgumentException("Invalid PID");
        IntPtr h=H(endpoint);
        try { Marshal.ThrowExceptionForHR(((Setter)Method(25,typeof(Setter)))(factory,pid,flow,role,h)); }
        finally { WindowsDeleteString(h); }
    }
    public void Dispose() { if(factory!=IntPtr.Zero) Marshal.Release(factory); factory=IntPtr.Zero; }
}
'@
}
function Check-App($app) {
    if ($app.HasExited -or $app.Id -le 0 -or $app.Path -ne $exe) { throw 'Hermes process changed. Rerun with Hermes open.' }
}
function Read-Routes($app) {
    Check-App $app
    foreach ($f in 0,1) { foreach ($r in 0,1,2) { Read-Endpoint $app $f $r } }
}
function Read-Endpoint($app,$f,$r) {
    $policy.Read($app.Id,$f,$r)
}
function Check-Routes($routes) {
    if ($routes.Count -ne 6) { throw 'Incomplete route snapshot.' }
    foreach ($i in 0..5) {
        $f=[int]($i -ge 3)
        $pattern=[regex]::Escape($prefix+"{0.0.$f.00000000}.")+'\{[a-f0-9-]{36}\}'+[regex]::Escape('#{'+$classes[$f]+'}')
        if ($routes[$i] -isnot [string] -or ($routes[$i] -and $routes[$i] -notmatch "^$pattern\z")) { throw "Unexpected endpoint format at index $i" }
    }
}
function Verify-All($expected) {
    foreach ($app in $apps) {
        $actual=@(Read-Routes $app)
        foreach ($i in 0..5) { if ($actual[$i] -ne $expected[$i]) { throw "Policy mismatch: PID $($app.Id), index $i" } }
    }
}
$script:warnedEmpty=$false
$policy=New-Object MiniEndpointPolicy
try {
    Write-Output "Hermes Agent.exe PIDs: $($apps.Id -join ', ')"
    if ($Rollback) {
        $saved=Get-Content -LiteralPath $backup -Raw | ConvertFrom-Json
        if ($saved.family -ne $package.PackageFamilyName) { throw 'Backup package mismatch.' }
        $wanted=$saved.routes
    } else {
        $before=@(Read-Routes $apps[0]); Check-Routes $before
        $wanted=@($targets[0],$targets[0],$targets[0],$targets[1],$targets[1],$targets[1])
    }
    Check-Routes $wanted
    foreach ($i in 0..5) {
        $current=if ($Rollback) { 'restore snapshot' } elseif ($before[$i]) { $before[$i] } else { 'system default' }
        $dest=if ($wanted[$i]) { $wanted[$i] } else { 'system default' }
        Write-Output "$($names[[int]($i -ge 3)]) / $($roles[$i%3]): $current -> $dest"
    }
    if (!$Rollback) { Verify-All $before }
    if (!$Apply -and !$Rollback) { Write-Output 'Dry run: checked persisted policy for all listed PIDs; no changes.'; return }
    if ($Apply) {
        if (($before -join '|') -eq ($wanted -join '|')) { Write-Output 'Already routed; readback verified.'; return }
        if (Test-Path -LiteralPath $backup) { throw "Existing baseline: $backup. Roll back before reapplying." }
        $json=@{family=$package.PackageFamilyName;routes=$before} | ConvertTo-Json -Compress
        $file=[IO.File]::Open($backup,'CreateNew','Write','None')
        try { $bytes=[Text.Encoding]::UTF8.GetBytes($json); $file.Write($bytes,0,$bytes.Length); $file.Flush($true) } finally { $file.Dispose() }
        Write-Output "Rollback snapshot: $backup"
    }
    # Do not require a readable intermediate policy during partial writes or recovery.
    foreach ($app in $apps) {
        foreach ($i in 0..5) {
            $f=[int]($i -ge 3); $r=$i%3
            Check-App $app
            $policy.Write($app.Id,$f,$r,$wanted[$i])
        }
    }
    Verify-All $wanted
    if ($Rollback) { [IO.File]::Move($backup,$backup+'.restored-'+[guid]::NewGuid().ToString('N')) }
    if ($Rollback -and $script:warnedEmpty) { Write-Output 'Rollback matches empty policy store; direct readback unavailable.' }
    else { Write-Output 'Verified persisted render and capture policy for all listed PIDs and roles.' }
} finally { $policy.Dispose() }