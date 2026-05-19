"""
3DISM QALAM - Input Shaper Panel
Bambu-lab inspired, green-on-black, clean cards.

Replaces the default 'input_shaper' panel with a themed surface:
  - Two big cards (X axis, Y axis) showing current shaper type +
    frequency, with ± buttons to adjust frequency live.
  - A shaper-type selector (combo per axis).
  - Auto-calibrate buttons (Measure X / Y / Both) — runs the standard
    SHAPER_CALIBRATE flow if an ADXL is connected.

Note: manual changes only persist for the current session unless the
operator runs SAVE_CONFIG. We surface a small reminder in the footer.
Copyright (C) 2026  3DISM
"""

import json as _json
import logging
import urllib.request as _urlreq

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib, Pango
from ks_includes.screen_panel import ScreenPanel

GREEN       = "#22c55e"
GREEN_DARK  = "#16a34a"
DIM         = "#555"
WHITE       = "#e5e7eb"
SUBTEXT     = "#94a3b8"
WARN        = "#facc15"
ERROR       = "#ef4444"
CARD_BG     = "#1e1e1e"
CARD_BG_HI  = "#2a2a2a"
CARD_BORDER = "#333"

CSS_AXIS_CARD = (
    f"box {{"
    f"  background: {CARD_BG};"
    f"  border: 1px solid {CARD_BORDER};"
    f"  border-radius: 14px;"
    f"  padding: 8px 10px;"
    f"}}"
)

CSS_PM_BUTTON = (
    f"button {{"
    f"  background: {CARD_BG_HI};"
    f"  border: 1px solid {CARD_BORDER};"
    f"  border-radius: 10px;"
    f"  padding: 4px;"
    f"}}"
    f" button:active {{ background: #3a3a3a; }}"
)

CSS_PILL = (
    f"button {{"
    f"  background: {CARD_BG};"
    f"  border: 1px solid {CARD_BORDER};"
    f"  border-radius: 8px;"
    f"  padding: 4px 8px;"
    f"  min-width: 0px;"
    f"}}"
    f" button:active {{ background: {CARD_BG_HI}; }}"
)

CSS_PILL_SELECTED = (
    f"button {{"
    f"  background: {GREEN};"
    f"  color: black;"
    f"  border: 1px solid {GREEN};"
    f"  border-radius: 8px;"
    f"  padding: 4px 8px;"
    f"  min-width: 0px;"
    f"}}"
    f" button:active {{ background: {GREEN_DARK}; }}"
)

CSS_PRIMARY = (
    f"button {{"
    f"  background: {CARD_BG};"
    f"  border: 2px solid {GREEN};"
    f"  border-radius: 12px;"
    f"  padding: 6px;"
    f"}}"
    f" button:active {{ background: {CARD_BG_HI}; }}"
)

# Internal Klipper shaper-type names → short display labels.
# `2hump_ei` and `3hump_ei` were forcing the pill grid wider than the
# axis card cell can hold on a 1024×600 LCD (922 px content area, two
# cards side-by-side ⇒ 457 px each, ~425 px available after padding).
# Shortening the visible labels keeps the pill grid inside the card.
SHAPERS = [
    ("zv",        "zv"),
    ("mzv",       "mzv"),
    ("zvd",       "zvd"),
    ("ei",        "ei"),
    ("2hump_ei",  "2hump"),
    ("3hump_ei",  "3hump"),
]
FREQ_DELTA = 0.5  # Hz step per ±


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
        title = title or _("Input Shaper")
        super().__init__(screen, title)

        self.update_timer = None
        self.axis_widgets = {}    # axis -> dict of widgets

        main = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8,
                       margin_start=self._scaled_w(6), margin_end=self._scaled_w(6),
                       margin_top=self._scaled_h(4), margin_bottom=self._scaled_h(4),
                       hexpand=True, vexpand=True)
        main.pack_start(self._build_axis_row(),       True,  True,  0)
        main.pack_start(self._build_calibrate_row(), False, False, 0)
        main.pack_start(self._build_footer_hint(),    False, False, 0)
        self.content.add(main)

    # =========================================================
    # AXIS CARDS — X / Y side by side
    # =========================================================
    def _build_axis_row(self):
        row = Gtk.Box(spacing=8, homogeneous=True,
                      hexpand=True, vexpand=True)
        for axis in ("X", "Y"):
            row.pack_start(self._build_axis_card(axis), True, True, 0)
        return row

    def _build_axis_card(self, axis):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6,
                       hexpand=True, vexpand=True)
        self._apply_css(card, CSS_AXIS_CARD)

        # Title row
        title = Gtk.Label()
        title.set_markup(
            f'<span size="x-large" weight="bold" color="{SUBTEXT}">'
            f'{axis} AXIS</span>')
        title.set_halign(Gtk.Align.CENTER)
        card.pack_start(title, False, False, 0)

        # Big frequency readout
        freq_lbl = Gtk.Label()
        freq_lbl.set_markup(
            f'<span size="42000" weight="bold" color="{WHITE}">--</span>'
            f'<span size="large" color="{SUBTEXT}"> Hz</span>')
        freq_lbl.set_halign(Gtk.Align.CENTER)
        card.pack_start(freq_lbl, True, True, 0)

        # ± buttons
        pm_row = Gtk.Box(spacing=8, homogeneous=True, margin_top=self._scaled_h(4))
        minus = Gtk.Button()
        ml = Gtk.Label()
        ml.set_markup(
            f'<span size="x-large" weight="bold" color="{ERROR}">'
            f'−{FREQ_DELTA}</span>')
        minus.add(ml)
        minus.set_size_request(self._scaled_w(-1), self._scaled_h(48))
        minus.connect("clicked", self._on_freq_adjust, axis, -FREQ_DELTA)
        self._apply_css(minus, CSS_PM_BUTTON)
        pm_row.pack_start(minus, True, True, 0)

        plus = Gtk.Button()
        pl = Gtk.Label()
        pl.set_markup(
            f'<span size="x-large" weight="bold" color="{GREEN}">'
            f'+{FREQ_DELTA}</span>')
        plus.add(pl)
        plus.set_size_request(self._scaled_w(-1), self._scaled_h(48))
        plus.connect("clicked", self._on_freq_adjust, axis, +FREQ_DELTA)
        self._apply_css(plus, CSS_PM_BUTTON)
        pm_row.pack_start(plus, True, True, 0)
        card.pack_start(pm_row, False, False, 0)

        # Shaper-type label + pill grid.
        # 6 shapers in a single row was bleeding off the right edge of
        # the screen (each card is only ~457 px wide). Wrapping onto a
        # 2-row × 3-col grid keeps every pill comfortably tappable.
        st_label = Gtk.Label()
        st_label.set_markup(
            f'<span size="small" color="{SUBTEXT}">Shaper type</span>')
        st_label.set_halign(Gtk.Align.START)
        st_label.set_margin_start(4)
        st_label.set_margin_top(4)
        card.pack_start(st_label, False, False, 0)

        shaper_btns = {}
        st_grid = Gtk.Grid(row_homogeneous=True, column_homogeneous=True,
                           row_spacing=4, column_spacing=4)
        for idx, (sh_key, sh_label) in enumerate(SHAPERS):
            btn = Gtk.Button()
            l = Gtk.Label()
            # `small` (was `medium`) keeps the pill grid's natural width
            # inside the axis-card cell on a 1024×600 LCD.
            l.set_markup(
                f'<span size="small" weight="bold">{sh_label}</span>')
            btn.add(l)
            btn.set_size_request(self._scaled_w(-1), self._scaled_h(38))
            btn.connect("clicked", self._on_shaper_select, axis, sh_key)
            col = idx % 3
            row = idx // 3
            st_grid.attach(btn, col, row, 1, 1)
            shaper_btns[sh_key] = btn
        card.pack_start(st_grid, False, False, 0)

        self.axis_widgets[axis] = {
            'freq_lbl':    freq_lbl,
            'shaper_btns': shaper_btns,
            'shaper':      None,
            'freq':        0.0,
        }
        return card

    # =========================================================
    # CALIBRATE ROW — Measure X / Y / Both
    # =========================================================
    def _build_calibrate_row(self):
        bar = Gtk.Box(spacing=8, homogeneous=True,
                      margin_start=self._scaled_w(4), margin_end=self._scaled_w(4))
        for axis_label, axis_arg in [
            ("Measure X",   "x"),
            ("Measure Y",   "y"),
            ("Measure Both","both"),
        ]:
            btn = Gtk.Button()
            l = Gtk.Label()
            l.set_markup(
                f'<span size="medium" weight="bold" color="{GREEN}">'
                f'{axis_label}</span>')
            btn.add(l)
            btn.set_size_request(self._scaled_w(-1), self._scaled_h(52))
            btn.connect("clicked", self._on_calibrate, axis_arg)
            self._apply_css(btn, CSS_PRIMARY)
            bar.pack_start(btn, True, True, 0)
        return bar

    def _build_footer_hint(self):
        # 3DISM 2026-05-13: shortened text + dropped line-wrap + dropped top
        # margin + added bottom margin so descenders (p, g) on 800×480 LCDs
        # no longer clip against the bottom bezel. Original message was
        # "Manual ± applies for this session — run SAVE_CONFIG to persist".
        hint = Gtk.Label()
        hint.set_markup(
            f'<span size="small" color="{SUBTEXT}">'
            f'Run SAVE_CONFIG to persist changes'
            f'</span>')
        hint.set_halign(Gtk.Align.CENTER)
        hint.set_ellipsize(Pango.EllipsizeMode.END)
        hint.set_margin_bottom(self._scaled_h(2))
        return hint

    # =========================================================
    # ACTIONS
    # =========================================================
    def _on_freq_adjust(self, w, axis, delta):
        cur = self.axis_widgets[axis]['freq'] or 0.0
        new = max(0.0, min(133.0, round(cur + delta, 1)))
        self._send_shaper(axis, freq=new)
        self.axis_widgets[axis]['freq'] = new
        self._refresh_freq(axis)

    def _on_shaper_select(self, w, axis, shaper):
        self._send_shaper(axis, shaper=shaper)
        self.axis_widgets[axis]['shaper'] = shaper
        self._refresh_shaper_selection(axis)

    def _send_shaper(self, axis, freq=None, shaper=None):
        ax = axis.lower()
        cmd = "SET_INPUT_SHAPER"
        parts = []
        if freq is not None:
            parts.append(f"SHAPER_FREQ_{ax.upper()}={freq:.1f}")
        if shaper is not None:
            parts.append(f"SHAPER_TYPE_{ax.upper()}={shaper}")
        if not parts:
            return
        try:
            self._screen._ws.klippy.gcode_script(
                f"{cmd} {' '.join(parts)}")
        except Exception as e:
            logging.exception("SET_INPUT_SHAPER failed: %s", e)

    def _on_calibrate(self, w, axis_arg):
        # Standard Klipper resonance test. Requires a configured
        # [resonance_tester] section (typically with an ADXL345).
        if axis_arg == "both":
            cmd = "SHAPER_CALIBRATE"
        else:
            cmd = f"SHAPER_CALIBRATE AXIS={axis_arg}"
        # Confirm because this physically vibrates the head for ~30 s
        # and isn't free of risk if the bed isn't homed.
        self._screen._confirm_send_action(
            None,
            _("Run resonance calibration?\n\n"
              "The toolhead will vibrate audibly for ~30 s. "
              "Make sure the printer is homed and clear."),
            "printer.gcode.script",
            {"script": cmd},
        )

    # =========================================================
    # LIVE UPDATES
    # =========================================================
    def activate(self):
        if self.update_timer is None:
            self.update_timer = GLib.timeout_add_seconds(2, self._tick)
        self._refresh_all()

    def deactivate(self):
        if self.update_timer is not None:
            GLib.source_remove(self.update_timer)
            self.update_timer = None

    def _tick(self):
        self._refresh_all()
        return True

    def _query_input_shaper(self):
        """KlipperScreen's hardcoded ws_subscribe doesn't subscribe to
        the `input_shaper` printer object, so `get_stat()` returns
        nothing. Fall back to a direct HTTP query — same pattern as
        qalam_filament uses for QALAM_FILAMENT_STATE.
        """
        try:
            with _urlreq.urlopen(
                "http://127.0.0.1:7125/printer/objects/query?input_shaper",
                timeout=1.0,
            ) as resp:
                data = _json.load(resp)
            return data["result"]["status"].get("input_shaper", {}) or {}
        except Exception as e:
            logging.debug("query input_shaper failed: %s", e)
            return {}

    @staticmethod
    def _coerce_float(v):
        """KlipperScreen / moonraker can hand us scalars, strings, or
        nested dicts (e.g. {"value": "48.2"}) depending on the source.
        Coerce to a plain float; return None if we can't."""
        if v is None:
            return None
        if isinstance(v, (int, float)):
            return float(v)
        if isinstance(v, str):
            try:
                return float(v)
            except ValueError:
                return None
        if isinstance(v, dict):
            for k in ("value", "default", "current"):
                if k in v:
                    return Panel._coerce_float(v[k])
        return None

    @staticmethod
    def _coerce_str(v):
        if v is None:
            return None
        if isinstance(v, str):
            return v
        if isinstance(v, dict):
            for k in ("value", "default", "current"):
                if k in v:
                    return Panel._coerce_str(v[k])
        return None

    def _refresh_all(self):
        st = self._query_input_shaper()
        # Fall back to printer.cfg defaults if runtime state is empty
        # (e.g. before [input_shaper] has fired its first move).
        cfg = {}
        try:
            cfg = self._printer.get_config_section("input_shaper") or {}
        except Exception:
            pass

        for axis in ("X", "Y"):
            ax = axis.lower()
            f = self._coerce_float(st.get(f"shaper_freq_{ax}"))
            s = self._coerce_str(st.get(f"shaper_type_{ax}"))
            if f is None and cfg:
                f = self._coerce_float(cfg.get(f"shaper_freq_{ax}"))
            if s is None and cfg:
                s = self._coerce_str(cfg.get(f"shaper_type_{ax}"))
            if f is not None:
                self.axis_widgets[axis]['freq'] = f
                self._refresh_freq(axis)
            if s is not None:
                self.axis_widgets[axis]['shaper'] = s
                self._refresh_shaper_selection(axis)

    def _refresh_freq(self, axis):
        f = self.axis_widgets[axis]['freq']
        self.axis_widgets[axis]['freq_lbl'].set_markup(
            f'<span size="42000" weight="bold" color="{WHITE}">'
            f'{f:.1f}</span>'
            f'<span size="large" color="{SUBTEXT}"> Hz</span>')

    def _refresh_shaper_selection(self, axis):
        sel = self.axis_widgets[axis]['shaper']
        for sh, btn in self.axis_widgets[axis]['shaper_btns'].items():
            self._apply_css(btn,
                CSS_PILL_SELECTED if sh == sel else CSS_PILL)

    def process_update(self, action, data):
        if action != "notify_status_update":
            return
        if "input_shaper" in data:
            self._refresh_all()

    @staticmethod
    def _apply_css(widget, css_str):
        try:
            p = Gtk.CssProvider()
            p.load_from_data(css_str.encode())
            widget.get_style_context().add_provider(
                p, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        except Exception:
            pass
