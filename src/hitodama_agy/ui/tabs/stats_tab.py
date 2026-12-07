"""Stats tab for Kitodama: native Win32 CPU/GPU/RAM rings, Top apps, Disk, Network & Uptime."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QProgressBar, QVBoxLayout, QWidget

from hitodama_agy.ui.theme import (
    BORDER_SUBTLE,
    GOLD_ACCENT,
    GPU_LAVENDER,
    GREEN_DONE,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TILE_BG,
)

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_TH32CS_SNAPPROCESS = 0x00000002
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_PROCESS_VM_READ = 0x0010


class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


class _FileTime(ctypes.Structure):
    _fields_ = [("dwLowDateTime", wt.DWORD), ("dwHighDateTime", wt.DWORD)]


class _ProcessEntry32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wt.DWORD),
        ("cntUsage", wt.DWORD),
        ("th32ProcessID", wt.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wt.DWORD),
        ("cntThreads", wt.DWORD),
        ("th32ParentProcessID", wt.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wt.DWORD),
        ("szExeFile", ctypes.c_wchar * 260),
    ]


class _ProcessMemoryCounters(ctypes.Structure):
    _fields_ = [
        ("cb", wt.DWORD),
        ("PageFaultCount", wt.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


_prev_cpu_times: tuple[int, int, int] | None = None


def _ft_to_int(ft: _FileTime) -> int:
    return (int(ft.dwHighDateTime) << 32) | int(ft.dwLowDateTime)


def _sample_cpu_percent() -> int:
    """Compute Windows CPU utilization via GetSystemTimes (zero subprocesses)."""
    global _prev_cpu_times
    try:
        idle, kernel, user = _FileTime(), _FileTime(), _FileTime()
        ok = ctypes.windll.kernel32.GetSystemTimes(
            ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)
        )
        if not ok:
            return 0
        cur = (_ft_to_int(idle), _ft_to_int(kernel), _ft_to_int(user))
        prev = _prev_cpu_times
        _prev_cpu_times = cur
        if prev is None:
            return 0
        d_idle = cur[0] - prev[0]
        d_total = (cur[1] - prev[1]) + (cur[2] - prev[2])
        if d_total <= 0:
            return 0
        busy = max(0.0, float(d_total - d_idle))
        return max(0, min(100, int((busy / d_total) * 100.0)))
    except Exception:
        return 0


def _sample_top_apps(limit: int = 5) -> list[tuple[str, int]]:
    """Enumerate top processes by working-set MB using Win32 Toolhelp32 (zero PowerShell)."""
    k32 = ctypes.windll.kernel32
    psapi = ctypes.windll.psapi
    snap = k32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if snap == -1 or snap == wt.HANDLE(-1).value:
        return []
    totals: dict[str, int] = {}
    try:
        entry = _ProcessEntry32W()
        entry.dwSize = ctypes.sizeof(_ProcessEntry32W)
        if not k32.Process32FirstW(snap, ctypes.byref(entry)):
            return []
        while True:
            pid = int(entry.th32ProcessID)
            exe = str(entry.szExeFile)
            if pid > 4 and exe:
                h = k32.OpenProcess(
                    _PROCESS_QUERY_LIMITED_INFORMATION | _PROCESS_VM_READ, False, pid
                )
                if h:
                    try:
                        pmc = _ProcessMemoryCounters()
                        pmc.cb = ctypes.sizeof(_ProcessMemoryCounters)
                        if psapi.GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb):
                            name = exe.removesuffix(".exe").removesuffix(".EXE")[:18]
                            totals[name] = totals.get(name, 0) + int(pmc.WorkingSetSize)
                    finally:
                        k32.CloseHandle(h)
            if not k32.Process32NextW(snap, ctypes.byref(entry)):
                break
    except Exception:
        return []
    finally:
        k32.CloseHandle(snap)

    ranked = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)[:limit]
    return [(name, bytes_used // (1024 * 1024)) for name, bytes_used in ranked]


_prev_net: tuple[float, int, int] | None = None


def _sample_net_kbps() -> tuple[float, float]:
    """Compute aggregate IPv4 download/upload KB/s via iphlpapi GetIfTable."""
    global _prev_net
    try:
        iphlp = ctypes.windll.iphlpapi
        buf_size = wt.DWORD(0)
        iphlp.GetIfTable(None, ctypes.byref(buf_size), False)
        if buf_size.value <= 0:
            return 0.0, 0.0
        buf = ctypes.create_string_buffer(buf_size.value)
        if iphlp.GetIfTable(buf, ctypes.byref(buf_size), False) != 0:
            return 0.0, 0.0
        num_entries = int.from_bytes(buf.raw[:4], "little")
        row_size = 860
        rx, tx = 0, 0
        for i in range(min(num_entries, 32)):
            off = 4 + i * row_size
            if off + 580 > len(buf.raw):
                break
            if_type = int.from_bytes(buf.raw[off + 516 : off + 520], "little")
            if if_type == 24:
                continue
            rx += int.from_bytes(buf.raw[off + 552 : off + 556], "little")
            tx += int.from_bytes(buf.raw[off + 576 : off + 580], "little")
        now = time.monotonic()
        prev = _prev_net
        _prev_net = (now, rx, tx)
        if prev is None:
            return 0.0, 0.0
        dt = max(0.2, now - prev[0])
        down = max(0.0, (rx - prev[1]) / 1024.0 / dt)
        up = max(0.0, (tx - prev[2]) / 1024.0 / dt)
        return down, up
    except Exception:
        return 0.0, 0.0


@dataclass
class SystemStatsSnapshot:
    """Lightweight Windows system telemetry snapshot."""

    cpu_pct: int = 0
    gpu_pct: int = 0
    gpu_label: str = "NVIDIA"
    ram_pct: int = 0
    ram_used_gb: float = 0.0
    ram_total_gb: float = 0.0
    disk_used_gb: float = 0.0
    disk_total_gb: float = 0.0
    disk_pct: int = 0
    net_down_kbps: float = 0.0
    net_up_kbps: float = 0.0
    uptime_str: str = "0m"
    top_apps: list[tuple[str, int]] | None = None


def collect_system_stats() -> SystemStatsSnapshot:
    """Collect Windows CPU, RAM, GPU, Disk C:, uptime, and top apps with zero console flashes."""
    snap = SystemStatsSnapshot(top_apps=[])

    # RAM via GlobalMemoryStatusEx
    try:
        mem = _MemoryStatusEx()
        mem.dwLength = ctypes.sizeof(_MemoryStatusEx)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem))
        total_gb = mem.ullTotalPhys / (1024**3)
        avail_gb = mem.ullAvailPhys / (1024**3)
        snap.ram_total_gb = total_gb
        snap.ram_used_gb = max(0.0, total_gb - avail_gb)
        snap.ram_pct = int(mem.dwMemoryLoad)
    except Exception:
        pass

    # Disk C:
    try:
        usage = shutil.disk_usage("C:\\")
        snap.disk_total_gb = usage.total / (1024**3)
        snap.disk_used_gb = usage.used / (1024**3)
        snap.disk_pct = int((usage.used / max(1, usage.total)) * 100)
    except Exception:
        pass

    # Uptime
    try:
        ms = int(ctypes.windll.kernel32.GetTickCount64())
        mins = ms // 60000
        hrs, rem_m = divmod(mins, 60)
        days, rem_h = divmod(hrs, 24)
        if days > 0:
            snap.uptime_str = f"{days}d {rem_h}h"
        elif hrs > 0:
            snap.uptime_str = f"{hrs}h {rem_m}m"
        else:
            snap.uptime_str = f"{rem_m}m"
    except Exception:
        pass

    # GPU via nvidia-smi (utilization, VRAM, temperature)
    try:
        res = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
            creationflags=_NO_WINDOW,
        )
        if res.returncode == 0 and res.stdout.strip():
            parts = [p.strip() for p in res.stdout.strip().splitlines()[0].split(",")]
            snap.gpu_pct = int(float(parts[0]))
            if len(parts) >= 4:
                v_used = float(parts[1]) / 1024.0
                v_tot = float(parts[2]) / 1024.0
                temp = int(float(parts[3]))
                snap.gpu_label = f"{temp}°C · {v_used:.1f}/{v_tot:.0f}G"
    except Exception:
        pass

    snap.cpu_pct = _sample_cpu_percent()
    snap.net_down_kbps, snap.net_up_kbps = _sample_net_kbps()
    snap.top_apps = _sample_top_apps(5)
    return snap


class RingGaugeCard(QFrame):
    """Circular metric card (CPU gold, GPU lavender, RAM green)."""

    def __init__(self, title: str, color: str) -> None:
        super().__init__()
        self._title = title
        self._color = color
        self._pct = 0
        self._sub = "0%"
        self.setStyleSheet(
            f"background: {TILE_BG}; border: 1px solid {BORDER_SUBTLE}; border-radius: 16px;"
        )
        self.setMinimumHeight(112)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 8)
        lay.setSpacing(2)
        lay.addStretch(1)
        self.sub_lbl = QLabel("—")
        self.sub_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.sub_lbl.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 10px; border: none;")
        lay.addWidget(self.sub_lbl)

    def set_value(self, pct: int, sub: str) -> None:
        self._pct = max(0, min(100, pct))
        self._sub = sub
        self.sub_lbl.setText(sub)
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        cx = self.width() // 2
        cy = 44
        r = 28
        rect = self.rect()
        rect.setRect(cx - r, cy - r, r * 2, r * 2)

        painter.setPen(QPen(QColor("#262626"), 6))
        painter.drawEllipse(rect)

        painter.setPen(QPen(QColor(self._color), 6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawArc(rect, 90 * 16, int(-360 * 16 * (self._pct / 100.0)))

        painter.setPen(QColor(TEXT_PRIMARY))
        f = painter.font()
        f.setPointSize(11)
        f.setBold(True)
        painter.setFont(f)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, f"{self._pct}%")

        painter.setPen(QColor(self._color))
        f2 = painter.font()
        f2.setPointSize(9)
        f2.setBold(True)
        painter.setFont(f2)
        painter.drawText(0, 76, self.width(), 16, Qt.AlignmentFlag.AlignCenter, self._title)
        painter.end()


class _StatsBridge(QObject):
    updated = Signal(object)


class StatsTab(QWidget):
    """Kitodama Stats tab showing live Windows CPU/GPU/RAM/Disk/Top-apps telemetry."""

    def __init__(self) -> None:
        super().__init__()
        self._bridge = _StatsBridge()
        self._bridge.updated.connect(self._apply_snapshot)
        self._polling = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        gauges = QHBoxLayout()
        gauges.setSpacing(8)
        self.card_cpu = RingGaugeCard("CPU", GOLD_ACCENT)
        self.card_gpu = RingGaugeCard("GPU", GPU_LAVENDER)
        self.card_ram = RingGaugeCard("RAM", GREEN_DONE)
        gauges.addWidget(self.card_cpu)
        gauges.addWidget(self.card_gpu)
        gauges.addWidget(self.card_ram)
        root.addLayout(gauges)

        bottom = QHBoxLayout()
        bottom.setSpacing(8)

        apps_card = QFrame()
        apps_card.setStyleSheet(
            f"background: {TILE_BG}; border: 1px solid {BORDER_SUBTLE}; border-radius: 16px;"
        )
        a_lay = QVBoxLayout(apps_card)
        a_lay.setContentsMargins(12, 10, 12, 10)
        a_lay.setSpacing(5)
        a_head = QLabel("Top apps · RAM")
        a_head.setStyleSheet(
            f"color: {TEXT_PRIMARY}; font-size: 11px; font-weight: 700; border: none;"
        )
        a_lay.addWidget(a_head)

        self._app_rows: list[tuple[QLabel, QLabel, QProgressBar]] = []
        for _ in range(5):
            row = QHBoxLayout()
            row.setSpacing(6)
            nl = QLabel("—")
            nl.setStyleSheet(f"color: {TEXT_PRIMARY}; font-size: 11px; border: none;")
            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setTextVisible(False)
            bar.setFixedSize(54, 4)
            bar.setStyleSheet(
                f"QProgressBar {{ background: #222222; border-radius: 2px; border: none; }}"
                f"QProgressBar::chunk {{ background: {GOLD_ACCENT}; border-radius: 2px; }}"
            )
            vl = QLabel("")
            vl.setFixedWidth(52)
            vl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            vl.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 10px; border: none;")
            row.addWidget(nl, 1)
            row.addWidget(bar)
            row.addWidget(vl)
            a_lay.addLayout(row)
            self._app_rows.append((nl, vl, bar))
        a_lay.addStretch(1)
        bottom.addWidget(apps_card, 3)

        right_col = QVBoxLayout()
        right_col.setSpacing(8)

        disk_card = QFrame()
        disk_card.setStyleSheet(
            f"background: {TILE_BG}; border: 1px solid {BORDER_SUBTLE}; border-radius: 16px;"
        )
        d_lay = QVBoxLayout(disk_card)
        d_lay.setContentsMargins(12, 10, 12, 10)
        d_lay.setSpacing(4)
        d_top = QHBoxLayout()
        d_lbl = QLabel("DISK C:")
        d_lbl.setStyleSheet(
            f"color: {TEXT_MUTED}; font-size: 10px; font-weight: 700; border: none;"
        )
        self.disk_pct_lbl = QLabel("0%")
        self.disk_pct_lbl.setStyleSheet(
            f"color: {GOLD_ACCENT}; font-size: 10px; font-weight: 700; border: none;"
        )
        d_top.addWidget(d_lbl)
        d_top.addStretch(1)
        d_top.addWidget(self.disk_pct_lbl)
        self.disk_val = QLabel("—")
        self.disk_val.setStyleSheet(
            f"color: {TEXT_PRIMARY}; font-size: 12px; font-weight: 700; border: none;"
        )
        self.disk_bar = QProgressBar()
        self.disk_bar.setRange(0, 100)
        self.disk_bar.setTextVisible(False)
        self.disk_bar.setFixedHeight(5)
        self.disk_bar.setStyleSheet(
            f"QProgressBar {{ background: #242424; border-radius: 2px; border: none; }}"
            f"QProgressBar::chunk {{ background: {GOLD_ACCENT}; border-radius: 2px; }}"
        )
        d_lay.addLayout(d_top)
        d_lay.addWidget(self.disk_val)
        d_lay.addWidget(self.disk_bar)
        right_col.addWidget(disk_card)

        up_card = QFrame()
        up_card.setStyleSheet(
            f"background: {TILE_BG}; border: 1px solid {BORDER_SUBTLE}; border-radius: 16px;"
        )
        u_lay = QVBoxLayout(up_card)
        u_lay.setContentsMargins(12, 10, 12, 10)
        u_lay.setSpacing(3)
        u_top = QHBoxLayout()
        u_lbl = QLabel("NETWORK & UP")
        u_lbl.setStyleSheet(
            f"color: {TEXT_MUTED}; font-size: 10px; font-weight: 700; border: none;"
        )
        self.up_val = QLabel("—")
        self.up_val.setStyleSheet(
            f"color: {GOLD_ACCENT}; font-size: 10px; font-weight: 700; border: none;"
        )
        u_top.addWidget(u_lbl)
        u_top.addStretch(1)
        u_top.addWidget(self.up_val)
        self.net_val = QLabel("↓ 0 KB/s · ↑ 0 KB/s")
        self.net_val.setStyleSheet(
            f"color: {TEXT_PRIMARY}; font-size: 11px; font-weight: 600; border: none;"
        )
        u_lay.addLayout(u_top)
        u_lay.addWidget(self.net_val)
        right_col.addWidget(up_card)

        bottom.addLayout(right_col, 2)
        root.addLayout(bottom, 1)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._poll_if_visible)
        self._timer.start(3500)
        self.refresh_async()

    def _poll_if_visible(self) -> None:
        if self.isVisible():
            self.refresh_async()

    def refresh_async(self) -> None:
        if self._polling:
            return
        self._polling = True

        def _worker() -> None:
            try:
                snap = collect_system_stats()
                self._bridge.updated.emit(snap)
            finally:
                self._polling = False

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_snapshot(self, snap: SystemStatsSnapshot) -> None:
        cores = os.cpu_count() or 1
        self.card_cpu.set_value(snap.cpu_pct, f"{cores} logical cores")
        self.card_gpu.set_value(snap.gpu_pct, snap.gpu_label)
        self.card_ram.set_value(
            snap.ram_pct, f"{snap.ram_used_gb:.1f} / {snap.ram_total_gb:.0f} GB"
        )
        self.disk_val.setText(f"{snap.disk_used_gb:.0f} / {snap.disk_total_gb:.0f} GB")
        self.disk_pct_lbl.setText(f"{snap.disk_pct}%")
        self.disk_bar.setValue(snap.disk_pct)
        self.up_val.setText(snap.uptime_str)
        self.net_val.setText(f"↓ {snap.net_down_kbps:.0f} KB/s · ↑ {snap.net_up_kbps:.0f} KB/s")

        apps = snap.top_apps or []
        max_mb = max((mb for _, mb in apps), default=1) or 1
        for idx, (nl, vl, bar) in enumerate(self._app_rows):
            if idx < len(apps):
                name, mb = apps[idx]
                nl.setText(name)
                vl.setText(f"{mb} MB")
                bar.setValue(min(100, int((mb / max_mb) * 100)))
            else:
                nl.setText("—")
                vl.setText("")
                bar.setValue(0)
