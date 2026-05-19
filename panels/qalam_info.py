"""
3DISM QALAM - Info Panel
Bambu-lab inspired, green-on-black, clean cards. Matches qalam_filament.py
/ qalam_move.py / qalam_print.py / qalam_more.py / qalam_temperature.py.

Replaces the default 'system' panel with a focused at-a-glance info screen:
  - Big serial number + model badge at top
  - Card grid of key facts: hostname, IP, Klipper version, Moonraker
    version, MCU(s) firmware, uptime, free space.
Copyright (C) 2026  3DISM
"""

import logging
import os
import socket
from datetime import datetime, timedelta

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib, Pango
from ks_includes.screen_panel import ScreenPanel

# ----- Design language ------------------------------------------------------
GREEN       = "#22c55e"
DIM         = "#555"
WHITE       = "#e5e7eb"
SUBTEXT     = "#94a3b8"
CARD_BG     = "#1e1e1e"
CARD_BG_HI  = "#2a2a2a"
CARD_BORDER = "#333"

CSS_BADGE = (
    f"box {{"
    f"  background: {CARD_BG};"
    f"  border: 2px solid {GREEN};"
    f"  border-radius: 14px;"
    f"  padding: 16px 24px;"
    f"}}"
)

CSS_CARD = (
    f"box {{"
    f"  background: {CARD_BG};"
    f"  border: 1px solid {CARD_BORDER};"
    f"  border-radius: 10px;"
    f"  padding: 8px 12px;"
    f"}}"
)


def _read_text(path, default="—"):
    try:
        with open(path) as f:
            return f.read().strip() or default
    except Exception:
        return default


def _machine_model_from_serial(serial):
    """Best-effort model name from the serial prefix.
    Falls back to 'QALAM' if the pattern is unfamiliar.
    Override with /etc/machine-model if you want an explicit string.
    """
    explicit = _read_text("/etc/machine-model", default="")
    if explicit:
        return explicit
    if not serial or serial == "—":
        return "QALAM"
    s = serial.upper()
    if s.startswith("QLM-PRO-"):
        return "QALAM Pro"
    if s.startswith("QLM-REP-"):
        return "QALAM Rep"
    if s.startswith("QLM-"):
        return "QALAM"
    return "QALAM"


def _pretty_uptime():
    try:
        with open("/proc/uptime") as f:
            secs = float(f.read().split()[0])
        td = timedelta(seconds=int(secs))
        days = td.days
        hh, rem = divmod(td.seconds, 3600)
        mm, _ = divmod(rem, 60)
        if days:
            return f"{days}d {hh}h {mm}m"
        if hh:
            return f"{hh}h {mm}m"
        return f"{mm}m"
    except Exception:
        return "—"


def _local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.5)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "—"


def _free_space_gb(path="/"):
    try:
        stat = os.statvfs(path)
        free = stat.f_bavail * stat.f_frsize
        return f"{free / (1024**3):.1f} GB"
    except Exception:
        return "—"


def _format_duration_secs(secs):
    """Render a duration in seconds as a compact human-readable string.
    Examples: 90 -> '1m 30s', 7200 -> '2h 0m', 360000 -> '4d 4h',
              0 -> '—'.
    """
    try:
        secs = int(float(secs or 0))
    except (TypeError, ValueError):
        return "—"
    if secs <= 0:
        return "—"
    days = secs // 86400
    hh   = (secs % 86400) // 3600
    mm   = (secs % 3600) // 60
    ss   = secs % 60
    if days:
        return f"{days}d {hh}h"
    if hh:
        return f"{hh}h {mm}m"
    if mm:
        return f"{mm}m {ss}s"
    return f"{ss}s"


def _query_history_totals():
    """Hit moonraker's /server/history/totals — totals for ALL prints
    that have ever ran on this machine.
    Returns dict like {'total_jobs': 12, 'total_time': 432001, ...} or {}.
    """
    try:
        import urllib.request as ur, json as _json
        with ur.urlopen(
            "http://127.0.0.1:7125/server/history/totals", timeout=1.5
        ) as r:
            d = _json.load(r)
        return d.get("result", {}).get("job_totals", {}) or {}
    except Exception:
        return {}


def _query_longest_print():
    """Walk moonraker history and find the print with the longest
    `print_duration`. Returns (filename, seconds) or (None, 0).
    """
    try:
        import urllib.request as ur, json as _json
        # Pull a generous slice of history. Moonraker default limit is 50;
        # printers rarely go past a few hundred jobs.
        with ur.urlopen(
            "http://127.0.0.1:7125/server/history/list?limit=1000&order=desc",
            timeout=2.0,
        ) as r:
            d = _json.load(r)
        jobs = d.get("result", {}).get("jobs", []) or []
        best = (None, 0)
        for j in jobs:
            dur = float(j.get("print_duration") or j.get("total_duration") or 0)
            if dur > best[1]:
                best = (j.get("filename") or "—", dur)
        return best
    except Exception:
        return (None, 0)


class Panel(ScreenPanel):

    # ── 3DISM PANEL RESCALE v3 — runtime adaptation for non-1024×600 LCDs ──
    # Marker: _qalam_rescale_v3
    def _scaled_h(self, h):
        """Scale a hardcoded pixel height to the runtime screen.
        Reference design: 1024×600. Extra 0.875 compression on <600 screens
        compensates for non-text overhead (CSS padding, fixed spacing)."""
        if not hasattr(self, '_qalam_h_scale'):
            sh = getattr(self._screen, 'height', 600)
            self._qalam_h_scale = 1.0 if sh >= 600 else (sh / 600.0) * 0.875
        return int(h * self._qalam_h_scale) if h > 0 else h

    def _scaled_w(self, w):
        """Scale a hardcoded pixel width. Same compression rule as _scaled_h."""
        if not hasattr(self, '_qalam_w_scale'):
            sw = getattr(self._screen, 'width', 1024)
            self._qalam_w_scale = 1.0 if sw >= 1024 else (sw / 1024.0) * 0.92
        return int(w * self._qalam_w_scale) if w > 0 else w


    def __init__(self, screen, title, **kwargs):
        title = title or _("Info")
        super().__init__(screen, title)

        self.update_timer = None

        # ---- root layout ------------------------------------------
        main = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10,
                       margin_start=self._scaled_w(8), margin_end=self._scaled_w(8),
                       margin_top=self._scaled_h(6), margin_bottom=self._scaled_h(6),
                       hexpand=True, vexpand=True)
        main.pack_start(self._build_badge(),  False, False, 0)
        main.pack_start(self._build_grid(),   True,  True,  0)
        self.content.add(main)

    # =========================================================
    # TOP BADGE — model + serial
    # =========================================================
    def _build_badge(self):
        wrap = Gtk.Box(halign=Gtk.Align.CENTER, valign=Gtk.Align.START)

        self.serial_str = _read_text("/etc/machine-serial")
        self.model_str  = _machine_model_from_serial(self.serial_str)

        badge = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2,
                        halign=Gtk.Align.CENTER)
        self._apply_css(badge, CSS_BADGE)

        model_lbl = Gtk.Label()
        model_lbl.set_markup(
            f'<span size="xx-large" weight="bold" color="{GREEN}">'
            f'{self.model_str}</span>')
        model_lbl.set_halign(Gtk.Align.CENTER)
        badge.pack_start(model_lbl, False, False, 0)

        sn_lbl = Gtk.Label()
        sn_lbl.set_markup(
            f'<span size="medium" color="{SUBTEXT}">Serial </span>'
            f'<span size="large" weight="bold" color="{WHITE}">'
            f'{self.serial_str}</span>')
        sn_lbl.set_halign(Gtk.Align.CENTER)
        badge.pack_start(sn_lbl, False, False, 0)

        wrap.pack_start(badge, True, False, 0)
        return wrap

    # =========================================================
    # CARD GRID — key facts at a glance
    # =========================================================
    def _build_grid(self):
        cols = 2 if self._screen.vertical_mode else 3
        grid = Gtk.Grid(row_homogeneous=True, column_homogeneous=True,
                        row_spacing=8, column_spacing=8,
                        hexpand=True, vexpand=True)

        # Items: (key, label) — values come from _refresh() so we can
        # update them live without rebuilding cards.
        self.fact_labels = {}
        items = [
            ("hostname",      "Hostname"),
            ("ip",            "IP Address"),
            ("uptime",        "Uptime"),
            ("free_disk",     "Free disk"),
            ("total_print",   "Total print time"),
            ("longest_print", "Longest print"),
        ]
        for idx, (key, label) in enumerate(items):
            col = idx % cols
            row = idx // cols
            card = self._build_fact_card(label, "—", key)
            grid.attach(card, col, row, 1, 1)

        return grid

    def _build_fact_card(self, label, value, key):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4,
                       hexpand=True, vexpand=True)
        self._apply_css(card, CSS_CARD)

        lbl = Gtk.Label()
        lbl.set_markup(
            f'<span size="small" color="{SUBTEXT}">{label}</span>')
        lbl.set_halign(Gtk.Align.START)
        card.pack_start(lbl, False, False, 0)

        val = Gtk.Label()
        val.set_markup(
            f'<span size="large" weight="bold" color="{WHITE}">'
            f'{GLib.markup_escape_text(str(value))}</span>')
        val.set_halign(Gtk.Align.START)
        # Two-line allowed for cards that pack a value + subtext together
        # (Total print: "12h 4m" + "27 prints"; Longest: "3h 12m" + filename).
        val.set_line_wrap(True)
        val.set_lines(2)
        val.set_ellipsize(Pango.EllipsizeMode.END)
        card.pack_start(val, True, True, 0)

        self.fact_labels[key] = val
        return card

    # =========================================================
    # LIVE UPDATES — 5 s tick (most of these don't change often;
    # print stats refresh after every job too).
    # =========================================================
    def activate(self):
        if self.update_timer is None:
            self.update_timer = GLib.timeout_add_seconds(5, self._tick)
        self._refresh()

    def deactivate(self):
        if self.update_timer is not None:
            GLib.source_remove(self.update_timer)
            self.update_timer = None

    def _tick(self):
        self._refresh()
        return True

    def _refresh(self):
        # Print stats from moonraker history
        totals = _query_history_totals()
        total_print = _format_duration_secs(totals.get("total_time"))
        n_jobs = totals.get("total_jobs", 0) or 0

        longest_name, longest_secs = _query_longest_print()
        longest = _format_duration_secs(longest_secs)
        if longest_name and longest_secs > 0:
            # Show duration prominently with the filename underneath as
            # subtext (truncated). One markup string with two colours.
            short = (longest_name[:28] + "…") if len(longest_name) > 30 \
                    else longest_name
            longest_md = (
                f'<span size="large" weight="bold" color="{WHITE}">'
                f'{GLib.markup_escape_text(longest)}</span>'
                f'\n<span size="x-small" color="{SUBTEXT}">'
                f'{GLib.markup_escape_text(short)}</span>'
            )
        else:
            longest_md = (
                f'<span size="large" weight="bold" color="{WHITE}">—</span>'
            )

        # Total time gets the job count as a subtext line if we have it
        if total_print != "—" and n_jobs:
            total_md = (
                f'<span size="large" weight="bold" color="{WHITE}">'
                f'{total_print}</span>'
                f'\n<span size="x-small" color="{SUBTEXT}">'
                f'{n_jobs} prints</span>'
            )
        else:
            total_md = (
                f'<span size="large" weight="bold" color="{WHITE}">'
                f'{total_print}</span>'
            )

        items = {
            "hostname":      ("simple", socket.gethostname()),
            "ip":            ("simple", _local_ip()),
            "uptime":        ("simple", _pretty_uptime()),
            "free_disk":     ("simple", _free_space_gb()),
            "total_print":   ("markup", total_md),
            "longest_print": ("markup", longest_md),
        }
        for key, (kind, val) in items.items():
            lbl = self.fact_labels.get(key)
            if lbl is None:
                continue
            if kind == "markup":
                lbl.set_markup(val)
            else:
                lbl.set_markup(
                    f'<span size="large" weight="bold" color="{WHITE}">'
                    f'{GLib.markup_escape_text(str(val))}</span>')

    # =========================================================
    # CSS HELPER
    # =========================================================
    @staticmethod
    def _apply_css(widget, css_str):
        try:
            p = Gtk.CssProvider()
            p.load_from_data(css_str.encode())
            widget.get_style_context().add_provider(
                p, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        except Exception:
            pass
