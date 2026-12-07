"""Real Windows device telemetry (Wi-Fi, Bluetooth, Audio, Battery, Theme) & GSMTC media info."""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes as wt
import subprocess
import tempfile
import winreg
from dataclasses import dataclass
from pathlib import Path

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class _SystemPowerStatus(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", wt.BYTE),
        ("BatteryFlag", wt.BYTE),
        ("BatteryLifePercent", wt.BYTE),
        ("SystemStatusFlag", wt.BYTE),
        ("BatteryLifeTime", wt.DWORD),
        ("BatteryFullLifeTime", wt.DWORD),
    ]


@dataclass
class DeviceMediaSnapshot:
    """Live snapshot of Windows media session and device states."""

    media_title: str = "Nothing Playing"
    media_artist: str = "No active media session"
    media_app: str = ""
    media_playing: bool = False
    media_thumb_path: str = ""
    wifi_ssid: str = "Disconnected"
    wifi_signal: str = ""
    wifi_connected: bool = False
    bt_on: bool = True
    bt_label: str = "On"
    audio_name: str = "Speakers"
    dark_mode: bool = True
    battery_pct: int | None = None
    battery_plugged: bool = False


def _read_dark_mode() -> bool:
    try:
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return int(val) == 0
    except Exception:
        return True


def _read_battery() -> tuple[int | None, bool]:
    try:
        st = _SystemPowerStatus()
        ok = ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(st))
        if not ok or int(st.BatteryFlag) == 128 or int(st.BatteryLifePercent) > 100:
            return None, True
        return int(st.BatteryLifePercent), int(st.ACLineStatus) == 1
    except Exception:
        return None, False


_PS_PROBE = r"""
$ErrorActionPreference = 'SilentlyContinue'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$tMgr = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager,
         Windows.Media.Control, ContentType=WindowsRuntime]
$tProp = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties,
          Windows.Media.Control, ContentType=WindowsRuntime]
$tStream = [Windows.Storage.Streams.IRandomAccessStreamWithContentType,
            Windows.Storage.Streams, ContentType=WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.IsGenericMethod
})[0]
try {
    $op = $tMgr::RequestAsync()
    $mgr = $asTask.MakeGenericMethod($tMgr).Invoke($null, @($op)).GetAwaiter().GetResult()
    $all = @($mgr.GetSessions())
    $cur = $mgr.GetCurrentSession()
    $picked = $null
    $pickedProps = $null
    $pickedStatus = ''
    foreach ($cand in @($cur) + $all) {
        if ($null -eq $cand) { continue }
        $pOp = $cand.TryGetMediaPropertiesAsync()
        $p = $asTask.MakeGenericMethod($tProp).Invoke($null, @($pOp)).GetAwaiter().GetResult()
        if ([string]::IsNullOrWhiteSpace($p.Title)) { continue }
        $st = '' + $cand.GetPlaybackInfo().PlaybackStatus
        if ($null -eq $picked -or $st -eq 'Playing') {
            $picked = $cand
            $pickedProps = $p
            $pickedStatus = $st
            if ($st -eq 'Playing') { break }
        }
    }
    if ($picked -and $pickedProps) {
        $app = ($picked.SourceAppUserModelId -split '!')[0] -replace '\.exe$',''
        $out = ('MEDIA:' + $pickedProps.Title + '|' + $pickedProps.Artist +
                '|' + $pickedStatus + '|' + $app)
        Write-Output $out
        if ($pickedProps.Thumbnail) {
            $thumbOut = '__THUMB_PATH__'
            $sOp = $pickedProps.Thumbnail.OpenReadAsync()
            $rs = $asTask.MakeGenericMethod($tStream).Invoke(
                $null, @($sOp)).GetAwaiter().GetResult()
            $netStream = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($rs)
            $fs = [System.IO.File]::Create($thumbOut)
            $netStream.CopyTo($fs)
            $fs.Close()
            $netStream.Close()
            Write-Output ('THUMB:' + $thumbOut)
        }
    }
} catch {}
$wlan = netsh wlan show interfaces
$ssid = ($wlan | Select-String '^\s*SSID\s*:\s*(.+)$' |
    ForEach-Object { $_.Matches[0].Groups[1].Value.Trim() } | Select-Object -First 1)
$sig = ($wlan | Select-String '^\s*Signal\s*:\s*(.+)$' |
    ForEach-Object { $_.Matches[0].Groups[1].Value.Trim() } | Select-Object -First 1)
Write-Output ('WIFI:' + $ssid + '|' + $sig)
$bt = @(Get-PnpDevice -Class Bluetooth -Status OK)
Write-Output ('BT:' + $bt.Count)
$aud = (Get-CimInstance Win32_SoundDevice |
    Where-Object { $_.Status -eq 'OK' } | Select-Object -First 1).Name
Write-Output ('AUDIO:' + $aud)
"""


def collect_device_media() -> DeviceMediaSnapshot:
    """Query live Windows GSMTC media session, Wi-Fi, Bluetooth, audio, battery, and theme."""
    snap = DeviceMediaSnapshot()
    snap.dark_mode = _read_dark_mode()
    snap.battery_pct, snap.battery_plugged = _read_battery()

    thumb_path = str(Path(tempfile.gettempdir()) / "kitodama_media_thumb.png")
    script = _PS_PROBE.replace("__THUMB_PATH__", thumb_path.replace("'", "''"))
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    try:
        res = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
            creationflags=_NO_WINDOW,
        )
        for raw in res.stdout.splitlines():
            line = raw.strip()
            if line.startswith("MEDIA:") and "|" in line:
                parts = line[6:].split("|", 3)
                if len(parts) == 4:
                    title, artist, status, app = parts
                    if title.strip():
                        snap.media_title = title.strip()
                        snap.media_app = app.strip()
                        artist_str = artist.strip()
                        snap.media_artist = (
                            f"{artist_str} · {snap.media_app}"
                            if artist_str and snap.media_app
                            else (artist_str or snap.media_app or "Active Media")
                        )
                        snap.media_playing = status.strip().lower() == "playing"
            elif line.startswith("THUMB:"):
                candidate = line[6:].strip()
                if candidate and Path(candidate).exists():
                    snap.media_thumb_path = candidate
            elif line.startswith("WIFI:") and "|" in line:
                ssid, sig = line[5:].split("|", 1)
                if ssid.strip():
                    snap.wifi_connected = True
                    snap.wifi_ssid = ssid.strip()
                    snap.wifi_signal = sig.strip()
            elif line.startswith("BT:"):
                count = int(line[3:].strip() or "0")
                snap.bt_on = count > 0
                snap.bt_label = f"{count} active" if count > 0 else "Off"
            elif line.startswith("AUDIO:"):
                name = line[6:].strip()
                if name:
                    snap.audio_name = name[:22]
    except Exception:
        pass

    return snap
