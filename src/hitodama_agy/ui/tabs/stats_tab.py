"""Stats tab matching Hitodama UI: native Win32 CPU/GPU/RAM rings, Top apps, Disk, Uptime."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import shutil
import subprocess
import threading
from dataclasses import dataclass

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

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


def _sample_top_apps(limit: int = 4) -> list[tuple[str, str]]:
    """Enumerate top processes by working-set RAM using Win32 Toolhelp32 (zero PowerShell)."""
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
                            name = exe.removesuffix(".exe").removesuffix(".EXE")[:16]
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
    return [(name, f"{bytes_used // (1024 * 1024)} MB") for name, bytes_used in ranked]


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
    uptime_str: str = "0m"
    top_apps: list[tuple[str, str]] | None = None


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

    # GPU via nvidia-smi (CREATE_NO_WINDOW)
    try:
        res = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=utilization.gpu,name",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
            creationflags=_NO_WINDOW,
        )
        if res.returncode == 0 and res.stdout.strip():
            parts = res.stdout.strip().splitlines()[0].split(",")
            snap.gpu_pct = int(float(parts[0].strip()))
            if len(parts) > 1:
                snap.gpu_label = parts[1].strip()[:18]
    except Exception:
        pass

    snap.cpu_pct = _sample_cpu_percent()
    snap.top_apps = _sample_top_apps(4)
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

        self._app_rows: list[tuple[QLabel, QLabel]] = []
        for _ in range(4):
            row = QHBoxLayout()
            nl = QLabel("—")
            nl.setStyleSheet(f"color: {TEXT_PRIMARY}; font-size: 11px; border: none;")
            vl = QLabel("")
            vl.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 11px; border: none;")
            row.addWidget(nl)
            row.addStretch(1)
            row.addWidget(vl)
            a_lay.addLayout(row)
            self._app_rows.append((nl, vl))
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
        d_lay.setSpacing(2)
        d_lbl = QLabel("DISK C:")
        d_lbl.setStyleSheet(
            f"color: {TEXT_MUTED}; font-size: 10px; font-weight: 700; border: none;"
        )
        self.disk_val = QLabel("—")
        self.disk_val.setStyleSheet(
            f"color: {TEXT_PRIMARY}; font-size: 13px; font-weight: 700; border: none;"
        )
        d_lay.addWidget(d_lbl)
        d_lay.addWidget(self.disk_val)
        right_col.addWidget(disk_card)

        up_card = QFrame()
        up_card.setStyleSheet(
            f"background: {TILE_BG}; border: 1px solid {BORDER_SUBTLE}; border-radius: 16px;"
        )
        u_lay = QVBoxLayout(up_card)
        u_lay.setContentsMargins(12, 10, 12, 10)
        u_lay.setSpacing(2)
        u_lbl = QLabel("UP FOR")
        u_lbl.setStyleSheet(
            f"color: {TEXT_MUTED}; font-size: 10px; font-weight: 700; border: none;"
        )
        self.up_val = QLabel("—")
        self.up_val.setStyleSheet(
            f"color: {GOLD_ACCENT}; font-size: 13px; font-weight: 700; border: none;"
        )
        u_lay.addWidget(u_lbl)
        u_lay.addWidget(self.up_val)
        right_col.addWidget(up_card)

        bottom.addLayout(right_col, 2)
        root.addLayout(bottom, 1)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh_async)
        self._timer.start(4000)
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
        self.card_cpu.set_value(snap.cpu_pct, "Processor")
        self.card_gpu.set_value(snap.gpu_pct, snap.gpu_label)
        self.card_ram.set_value(snap.ram_pct, f"{snap.ram_used_gb:.1f}/{snap.ram_total_gb:.0f} GB")
        self.disk_val.setText(f"{snap.disk_used_gb:.0f} / {snap.disk_total_gb:.0f} GB")
        self.up_val.setText(snap.uptime_str)

        apps = snap.top_apps or []
        for idx, (nl, vl) in enumerate(self._app_rows):
            if idx < len(apps):
                nl.setText(apps[idx][0])
                vl.setText(apps[idx][1])
            else:
                nl.setText("—")
                vl.setText("")
