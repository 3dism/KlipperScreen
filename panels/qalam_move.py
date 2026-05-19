"""
3DISM QALAM - Move Panel
Mirrors qalam_filament.py structure exactly so the layout fits the same
content area without surprises.
Copyright (C) 2026  3DISM
"""

import logging
import re

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib, Pango
from ks_includes.screen_panel import ScreenPanel

# ----- Design language (same as qalam_filament.py) --------------------------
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

CSS_CARD = (
    f"button {{"
    f"  background: {CARD_BG};"
    f"  border: 1px solid {CARD_BORDER};"
    f"  border-radius: 12px;"
    f"  padding: 4px;"
    f"}}"
    f" button:active {{ background: {CARD_BG_HI}; }}"
)

CSS_CARD_PRIMARY = (
    f"button {{"
    f"  background: {CARD_BG};"
    f"  border: 2px solid {GREEN};"
    f"  border-radius: 12px;"
    f"  padding: 3px;"
    f"}}"
    f" button:active {{ background: {CARD_BG_HI}; }}"
)

CSS_CARD_DANGER = (
    f"button {{"
    f"  background: {CARD_BG};"
    f"  border: 2px solid {ERROR};"
    f"  border-radius: 12px;"
    f"  padding: 3px;"
    f"  color: {ERROR};"
    f"}}"
    f" button:active {{ background: #2a1010; }}"
)

CSS_PILL = (
    f"button {{"
    f"  background: {CARD_BG};"
    f"  border: 1px solid {CARD_BORDER};"
    f"  border-radius: 8px;"
    f"  padding: 2px 6px;"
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
    f"  padding: 2px 6px;"
    f"  min-width: 0px;"
    f"}}"
    f" button:active {{ background: {GREEN_DARK}; }}"
)

DEFAULT_DISTANCES = [".1", "1", "10", "50"]
DEFAULT_DISTANCE  = "10"
DEFAULT_SPEED_XY  = 50
DEFAULT_SPEED_Z   = 10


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


    def __init__(self, screen, title):
        title = title or _("Move")
        super().__init__(screen, title)

        # ---- distances --------------------------------------------
        self.distances = list(DEFAULT_DISTANCES)
        if self.ks_printer_cfg is not None:
            dis = self.ks_printer_cfg.get("move_distances", "")
            if re.match(r"^[0-9,\.\s]+$", dis):
                d = [str(i.strip()) for i in dis.split(",")]
                if 1 < len(d) <= 7:
                    self.distances = d
        self.distance = (DEFAULT_DISTANCE if DEFAULT_DISTANCE in self.distances
                         else self.distances[len(self.distances) // 2])

        # ---- speeds -----------------------------------------------
        self.speed_xy = self._read_cfg_int("move_speed_xy", DEFAULT_SPEED_XY)
        self.speed_z  = self._read_cfg_int("move_speed_z",  DEFAULT_SPEED_Z)

        self.invert_z = self._config.get_config()["main"].getboolean(
            "invert_z", False)

        # ---- state ------------------------------------------------
        self.update_timer = None
        self.labels    = {}
        self.dist_btns = {}
        self.jog_btns  = {}

        # Layout — copies qalam_filament.py structure 1:1.
        main = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4,
                       margin_start=self._scaled_w(6), margin_end=self._scaled_w(6),
                       margin_top=self._scaled_h(4), margin_bottom=self._scaled_h(2),
                       hexpand=True, vexpand=True)
        main.pack_start(self._build_position_row(), False, False, 0)
        main.pack_start(self._build_jog_grid(),     True,  True,  0)
        main.pack_start(self._build_distance_row(), False, False, 0)
        main.pack_start(self._build_footer(),       False, False, 0)
        self.content.add(main)

    # =========================================================
    # POSITION CARDS — matches filament's temp row
    # =========================================================
    def _build_position_row(self):
        row = Gtk.Box(spacing=6, homogeneous=True)
        for axis, icon in [("X", "arrow-right"),
                           ("Y", "arrow-up"),
                           ("Z", "z-farther")]:
            btn = Gtk.Button()
            self._apply_css(btn,
                f"button {{ background: {CARD_BG};"
                f" border: 1px solid {CARD_BORDER};"
                f" border-radius: 10px; padding: 2px 8px; }}"
                f" button:active {{ background: {CARD_BG_HI}; }}")
            inner = Gtk.Box(spacing=4, halign=Gtk.Align.CENTER)
            img = self._gtk.Image(icon, self._gtk.img_scale * 0.5,
                                  self._gtk.img_scale * 0.5)
            inner.pack_start(img, False, False, 0)
            lbl = Gtk.Label()
            lbl.set_markup(
                f'<span size="small" color="{DIM}">{axis} </span>'
                f'<span color="{WHITE}"><b>?</b></span>')
            inner.pack_start(lbl, False, False, 0)
            btn.add(inner)
            self.labels[f'pos_{axis.lower()}_lbl'] = lbl
            row.pack_start(btn, True, True, 0)
        return row

    # =========================================================
    # JOG GRID — 2x3 (matches filament's 2x2 action grid pattern)
    # Top row: positives (X+, Y+, Z+)
    # Bottom row: negatives (X-, Y-, Z-)
    # =========================================================
    def _build_jog_grid(self):
        grid = Gtk.Grid(row_homogeneous=True, column_homogeneous=True,
                        row_spacing=4, column_spacing=4,
                        hexpand=True, vexpand=True)

        actions = [
            # (icon,        label, axis, dir, col, row)
            ("arrow-right", "X+",  "X",  "+", 0, 0),
            ("arrow-up",    "Y+",  "Y",  "+", 1, 0),
            ("z-farther",   "Z+",  "Z",  "+", 2, 0),
            ("arrow-left",  "X-",  "X",  "-", 0, 1),
            ("arrow-down",  "Y-",  "Y",  "-", 1, 1),
            ("z-closer",    "Z-",  "Z",  "-", 2, 1),
        ]
        for icon, label, axis, direction, col, row in actions:
            btn = self._gtk.Button(icon, label)
            btn.connect("clicked", self._on_jog, axis, direction)
            btn.set_hexpand(True)
            btn.set_vexpand(True)
            self._apply_css(btn, CSS_CARD)
            self.jog_btns[label.lower()] = btn
            grid.attach(btn, col, row, 1, 1)
        return grid

    # =========================================================
    # DISTANCE PILL ROW
    # =========================================================
    def _build_distance_row(self):
        wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        title = Gtk.Label()
        title.set_markup(
            f'<span size="small" color="{SUBTEXT}">Move distance (mm)</span>')
        title.set_halign(Gtk.Align.START)
        title.set_margin_start(8)
        title.set_margin_top(2)
        wrap.pack_start(title, False, False, 0)

        row = Gtk.Box(spacing=4, homogeneous=True,
                      margin_start=self._scaled_w(6), margin_end=self._scaled_w(6))
        for d in self.distances:
            btn = Gtk.Button()
            lbl = Gtk.Label()
            lbl.set_markup(f'<span size="x-large" weight="bold">{d}</span>')
            btn.add(lbl)
            btn.connect("clicked", self._on_distance, d)
            btn.set_size_request(self._scaled_w(-1), self._scaled_h(56))
            row.pack_start(btn, True, True, 0)
            self.dist_btns[d] = btn
        wrap.pack_start(row, False, False, 0)

        self._refresh_distance_selection()
        return wrap

    def _refresh_distance_selection(self):
        for d, btn in self.dist_btns.items():
            self._apply_css(btn,
                CSS_PILL_SELECTED if d == self.distance else CSS_PILL)

    def _on_distance(self, w, d):
        self.distance = d
        self._refresh_distance_selection()

    # =========================================================
    # FOOTER — Home + Disable Steppers, side-by-side
    # Matches filament's status_bar shape (Box, no fixed height).
    # =========================================================
    def _build_footer(self):
        # Two big tap targets side-by-side, each ~70 px tall — these are
        # actions, not status labels, so they need real touch-target size.
        bar = Gtk.Box(spacing=6, homogeneous=True,
                      margin_start=self._scaled_w(6), margin_end=self._scaled_w(6),
                      margin_top=self._scaled_h(4), margin_bottom=self._scaled_h(4))

        # HOME — primary green outline, single tap = G28
        home = Gtk.Button()
        hl = Gtk.Label()
        hl.set_markup(
            f'<span size="x-large" weight="bold" color="{GREEN}">'
            f'⌂  Home</span>')
        home.add(hl)
        home.set_size_request(self._scaled_w(-1), self._scaled_h(70))
        home.connect("clicked", lambda *_: self._send_gcode("G28"))
        self._apply_css(home, CSS_CARD_PRIMARY)
        bar.pack_start(home, True, True, 0)

        # DISABLE STEPPERS — destructive red outline, with confirm dialog
        dis = Gtk.Button()
        dl = Gtk.Label()
        dl.set_markup(
            f'<span size="x-large" weight="bold" color="{ERROR}">'
            f'⚠  Disable Steppers</span>')
        dis.add(dl)
        dis.set_size_request(self._scaled_w(-1), self._scaled_h(70))
        dis.connect(
            "clicked",
            self._screen._confirm_send_action,
            _("Are you sure you wish to disable steppers? "
              "Z will drop on most printers."),
            "printer.gcode.script",
            {"script": "M18"},
        )
        self._apply_css(dis, CSS_CARD_DANGER)
        bar.pack_start(dis, True, True, 0)
        return bar

    # =========================================================
    # ACTIONS
    # =========================================================
    def _on_jog(self, w, axis, direction):
        st = self._printer.state
        if st == "printing":
            self._screen.show_popup_message(
                _("Cannot jog during a print. Pause first."))
            return

        if axis.lower() != "z":
            inverted = self._config.get_config()["main"].getboolean(
                f"invert_{axis.lower()}", False)
            if inverted:
                direction = "-" if direction == "+" else "+"
        else:
            if self.invert_z:
                direction = "-" if direction == "+" else "+"

        speed = self.speed_z if axis.lower() == "z" else self.speed_xy
        feed = max(60, 60 * int(speed))
        dist = f"{direction}{self.distance}"
        script = f"G91\nG0 {axis}{dist} F{feed}"
        self._send_gcode(script)
        try:
            if self._printer.get_stat("gcode_move", "absolute_coordinates"):
                self._send_gcode("G90")
        except Exception:
            pass

    # ----- helpers -------------------------------------------
    def _read_cfg_int(self, key, fallback):
        try:
            if self.ks_printer_cfg is not None:
                v = self.ks_printer_cfg.getint(key, None)
                if v is not None:
                    return v
        except Exception:
            pass
        try:
            return self._config.get_config()["main"].getint(key, fallback)
        except Exception:
            return fallback

    def _send_gcode(self, script):
        try:
            self._screen._ws.klippy.gcode_script(script)
        except Exception as e:
            logging.exception("gcode send failed: %s", e)

    # =========================================================
    # LIVE UPDATES
    # =========================================================
    def activate(self):
        if self.update_timer is None:
            self.update_timer = GLib.timeout_add_seconds(1, self._tick)
        self._refresh_position()

    def deactivate(self):
        if self.update_timer is not None:
            GLib.source_remove(self.update_timer)
            self.update_timer = None

    def _tick(self):
        self._refresh_position()
        return True

    def _refresh_position(self):
        try:
            homed = self._printer.get_stat("toolhead", "homed_axes") or ""
            pos   = self._printer.get_stat("gcode_move", "gcode_position")
        except Exception:
            return
        if not isinstance(pos, (list, tuple)) or len(pos) < 3:
            pos = [None, None, None]

        for i, axis in enumerate(("x", "y", "z")):
            lbl = self.labels.get(f'pos_{axis}_lbl')
            if not lbl:
                continue
            if axis not in homed.lower() or pos[i] is None:
                lbl.set_markup(
                    f'<span size="small" color="{DIM}">{axis.upper()} </span>'
                    f'<span color="{WARN}"><b>?</b></span>')
            else:
                lbl.set_markup(
                    f'<span size="small" color="{DIM}">{axis.upper()} </span>'
                    f'<span color="{WHITE}"><b>{pos[i]:.1f}</b></span>')

    def process_update(self, action, data):
        if action != "notify_status_update":
            return
        if "gcode_move" in data or "toolhead" in data:
            self._refresh_position()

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
