"""
3DISM QALAM - Fine Tuning Panel (themed)
Bambu-lab inspired, green-on-black, clean cards. Matches qalam_filament.py
/ qalam_temperature.py.

Replaces the default 'fine_tune' panel. Same behaviour and gcodes —
just a coherent, big-tap-target theme.

Layout:
  ┌───────────────┬───────────────┬───────────────┐
  │  Z OFFSET     │  SPEED %      │  EXTRUSION %  │
  │   +0.000 mm   │   100 %       │   100 %       │
  │  [-] [+] [↺]  │  [-] [+] [↺]  │  [-] [+] [↺]  │
  │  step: .01 .05│  step: 5  25  │  step: 1   2  │
  └───────────────┴───────────────┴───────────────┘
Copyright (C) 2026  3DISM
"""

import logging
import re

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk, GLib, Pango
from ks_includes.KlippyGcodes import KlippyGcodes
from ks_includes.screen_panel import ScreenPanel


# ----- KlipperScreen theme override -----------------------------------------
# The base KS theme paints a white background on Gtk.Label widgets in
# certain states. We register a global high-priority rule that strips
# the background from any label flagged with `qalam-clear-bg`. Other
# qalam_* panels do the same; the helper is idempotent so it's safe to
# call from every panel that wants the override.
def _install_theme_overrides_once():
    if getattr(_install_theme_overrides_once, "_done", False):
        return
    try:
        prov = Gtk.CssProvider()
        prov.load_from_data(
            b".qalam-clear-bg, .qalam-clear-bg label, "
            b".qalam-clear-bg * { "
            b"  background: transparent;"
            b"  background-color: rgba(0,0,0,0);"
            b"  background-image: none;"
            b"  box-shadow: none;"
            b"}"
        )
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), prov,
            Gtk.STYLE_PROVIDER_PRIORITY_USER)   # USER (800) > APPLICATION (600)
        _install_theme_overrides_once._done = True
    except Exception as e:
        logging.exception("install theme overrides failed: %s", e)


# ----- Design language ------------------------------------------------------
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
    f"box {{"
    f"  background: {CARD_BG};"
    f"  border: 1px solid {CARD_BORDER};"
    f"  border-radius: 12px;"
    f"  padding: 4px 8px;"   # tightened further (was 6px 12px) for 800×480 LCDs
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

CSS_RESET_BUTTON = (
    f"button {{"
    f"  background: {CARD_BG};"
    f"  border: 1px solid {WARN};"
    f"  border-radius: 10px;"
    f"  padding: 4px;"
    f"  color: {WARN};"
    f"}}"
    f" button:active {{ background: {CARD_BG_HI}; }}"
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


    # Defaults; can be overridden via [printer ...] ks_printer_cfg.
    # Six tunable parameters now (was three) — top row keeps the
    # original Z / Speed / Extrusion (the most common adjustments).
    # Bottom row adds Fan / Pressure Advance / Square Corner Velocity.
    z_deltas      = ["0.01", "0.05"]
    speed_deltas  = ["5", "25"]
    extrude_deltas = ["1", "2"]
    fan_deltas    = ["5", "10"]      # %; range 0..100
    pa_deltas     = ["0.005", "0.02"]  # mm/s²; typical 0..1.0
    scv_deltas    = ["0.5", "1.0"]   # mm/s; typical 1..15

    def __init__(self, screen, title):
        title = title or _("Fine Tuning")
        super().__init__(screen, title)
        _install_theme_overrides_once()

        # State
        self.z_delta = self.z_deltas[-1]
        self.s_delta = self.speed_deltas[-1]
        self.e_delta = self.extrude_deltas[-1]
        self.f_delta = self.fan_deltas[-1]
        self.p_delta = self.pa_deltas[-1]
        self.v_delta = self.scv_deltas[-1]
        self.z_offset  = 0.0
        self.speed     = 100
        self.extrusion = 100
        self.fan_speed = 0       # %, 0..100 — read from process_update
        self.pressure_advance = 0.0
        self.square_corner_velocity = 5.0   # Klipper default

        # Optional override for Z baby-step values from printer config
        if self.ks_printer_cfg is not None:
            bs = self.ks_printer_cfg.get("z_babystep_values", "")
            if re.match(r"^[0-9,\.\s]+$", bs):
                bs = [str(i.strip()) for i in bs.split(",")]
                if 1 < len(bs) < 4:
                    self.z_deltas = bs
                    self.z_delta  = self.z_deltas[-1]

        # Widget refs — six kinds now
        self.value_lbls = {}
        self.delta_btns = {k: {} for k in ('z', 'speed', 'extrude',
                                            'fan', 'pa', 'scv')}

        # Layout: 2x3 grid (Z / Speed / Extrusion on top, Fan / PA / SCV
        # on bottom). Use Gtk.Grid for per-cell sizing, vexpand row by row.
        # 3DISM 2026-05-13: tightened spacing/margins so 3 cols × 2 rows
        # fit inside 800×480 LCD without horizontal or vertical bleed.
        grid = Gtk.Grid(row_homogeneous=True, column_homogeneous=True,
                        row_spacing=4, column_spacing=4,
                        hexpand=True, vexpand=True,
                        margin_start=self._scaled_w(3), margin_end=self._scaled_w(3),
                        margin_top=self._scaled_h(2), margin_bottom=self._scaled_h(2))

        # ── Row 0: existing Z / Speed / Extrusion ────────────────────
        grid.attach(self._build_card(
            kind='z', title="Z OFFSET", unit="mm",
            value_fmt=lambda v: f"{v:+.3f}",
            deltas=self.z_deltas,
            delta_label_fn=lambda d: d,
            on_step=self._on_z_step, on_reset=self._on_z_reset,
        ), 0, 0, 1, 1)

        grid.attach(self._build_card(
            kind='speed', title="SPEED", unit="%",
            value_fmt=lambda v: f"{int(v)}",
            deltas=self.speed_deltas,
            delta_label_fn=lambda d: f"{d}%",
            on_step=self._on_speed_step, on_reset=self._on_speed_reset,
        ), 1, 0, 1, 1)

        grid.attach(self._build_card(
            kind='extrude', title="EXTRUSION", unit="%",
            value_fmt=lambda v: f"{int(v)}",
            deltas=self.extrude_deltas,
            delta_label_fn=lambda d: f"{d}%",
            on_step=self._on_extrude_step, on_reset=self._on_extrude_reset,
        ), 2, 0, 1, 1)

        # ── Row 1: new Fan / Pressure Advance / Square Corner Velocity ──
        # Fan: part-cooling fan only (Klipper [fan]). 0..100%.
        grid.attach(self._build_card(
            kind='fan', title="FAN", unit="%",
            value_fmt=lambda v: f"{int(v)}",
            deltas=self.fan_deltas,
            delta_label_fn=lambda d: f"{d}%",
            on_step=self._on_fan_step, on_reset=self._on_fan_reset,
        ), 0, 1, 1, 1)

        # Pressure Advance: per-extruder, set via SET_PRESSURE_ADVANCE.
        # Common range 0..0.2 for direct, 0..1.0 for bowden.
        # 3DISM 2026-05-13: shortened title PRESSURE ADVANCE → PRESSURE so
        # the card's min-width stops pushing the grid past the LCD's right
        # edge on 800×480 panels.
        grid.attach(self._build_card(
            kind='pa', title="PRESSURE", unit="",
            value_fmt=lambda v: f"{v:.4f}",
            deltas=self.pa_deltas,
            delta_label_fn=lambda d: d,
            on_step=self._on_pa_step, on_reset=self._on_pa_reset,
        ), 1, 1, 1, 1)

        # Square Corner Velocity: set via SET_VELOCITY_LIMIT
        # SQUARE_CORNER_VELOCITY=. Affects how the toolhead handles
        # direction changes — useful for tuning corner quality
        # / vibration during a print.
        # 3DISM 2026-05-13: shortened title SQUARE CORNER V → CORNER VEL.
        grid.attach(self._build_card(
            kind='scv', title="CORNER VEL", unit="mm/s",
            value_fmt=lambda v: f"{v:.1f}",
            deltas=self.scv_deltas,
            delta_label_fn=lambda d: d,
            on_step=self._on_scv_step, on_reset=self._on_scv_reset,
        ), 2, 1, 1, 1)

        self.content.add(grid)

    # ===========================================================
    # CARD BUILDER
    # ===========================================================
    def _build_card(self, kind, title, unit, value_fmt, deltas,
                    delta_label_fn, on_step, on_reset):
        # spacing tightened from 6 → 4 → 2: each step shaves ~6px per card
        # so the bottom row's step pills aren't clipped on smaller LCDs.
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2,
                       hexpand=True, vexpand=False)
        self._apply_css(card, CSS_CARD)

        # Title — ellipsize so a long title (e.g. "PRESSURE") never
        # forces the card's min-width past the column's natural share.
        t = Gtk.Label()
        t.set_markup(
            f'<span size="medium" weight="bold" color="{SUBTEXT}">'
            f'{title}</span>')
        t.set_halign(Gtk.Align.CENTER)
        t.set_ellipsize(Pango.EllipsizeMode.END)
        card.pack_start(t, False, False, 0)

        # Big value readout (e.g. "100 %"  or  "+0.000 mm")
        # 3DISM 2026-05-13: switched from absolute "36000" (35pt, ignores
        # screen size) to relative "xx-large" (1.728 × font_size). Auto-
        # shrinks from ~38pt on 1024×600 to ~31pt on 800×480, freeing
        # ~40 px of horizontal min-width per card so 3 columns fit.
        val = Gtk.Label()
        val.set_markup(
            f'<span size="xx-large" weight="bold" color="{WHITE}">--</span>'
            f'<span size="medium" color="{SUBTEXT}"> {unit}</span>')
        val.set_halign(Gtk.Align.CENTER)
        # Force transparent background so KS theme doesn't paint a white box.
        val.get_style_context().add_class("qalam-clear-bg")
        card.pack_start(val, False, False, 0)
        self.value_lbls[kind] = (val, unit, value_fmt)
        self._refresh_value(kind)

        # − / ↺ / + row (reset in middle, ± on sides)
        pm_row = Gtk.Box(spacing=4, homogeneous=True, margin_top=self._scaled_h(2))

        minus = Gtk.Button()
        ml = Gtk.Label()
        ml.set_markup(
            f'<span size="xx-large" weight="bold" color="{ERROR}">−</span>')
        minus.add(ml)
        minus.set_size_request(self._scaled_w(-1), self._scaled_h(44))
        minus.connect("clicked", on_step, "-")
        self._apply_css(minus, CSS_PM_BUTTON)
        pm_row.pack_start(minus, True, True, 0)

        reset = Gtk.Button()
        rl = Gtk.Label()
        rl.set_markup(
            f'<span size="x-large" weight="bold" color="{WARN}">↺</span>')
        reset.add(rl)
        reset.set_size_request(self._scaled_w(-1), self._scaled_h(44))
        reset.connect("clicked", on_reset)
        self._apply_css(reset, CSS_RESET_BUTTON)
        pm_row.pack_start(reset, True, True, 0)

        plus = Gtk.Button()
        pl = Gtk.Label()
        pl.set_markup(
            f'<span size="xx-large" weight="bold" color="{GREEN}">+</span>')
        plus.add(pl)
        plus.set_size_request(self._scaled_w(-1), self._scaled_h(44))
        plus.connect("clicked", on_step, "+")
        self._apply_css(plus, CSS_PM_BUTTON)
        pm_row.pack_start(plus, True, True, 0)

        card.pack_start(pm_row, False, False, 0)

        # Step pills — the "step" label was dropped to fit 2 rows on the
        # 1024×600 LCD; the pill row alone is self-explanatory and recovers
        # ~20px of vertical space per card.
        step_row = Gtk.Box(spacing=4, homogeneous=True)
        for d in deltas:
            btn = Gtk.Button()
            lbl = Gtk.Label()
            lbl.set_markup(
                f'<span size="medium" weight="bold">{delta_label_fn(d)}</span>')
            btn.add(lbl)
            btn.set_size_request(self._scaled_w(-1), self._scaled_h(32))
            btn.connect("clicked", self._on_delta_pick, kind, d)
            step_row.pack_start(btn, True, True, 0)
            self.delta_btns[kind][d] = btn
        card.pack_start(step_row, False, False, 0)

        self._refresh_delta_selection(kind)
        return card

    # ===========================================================
    # VALUE RENDERING
    # ===========================================================
    # Map kind → (current-value-attr, default-value, default-tolerance)
    # for the "is value at default?" check that drives white vs green
    # text. Tolerance handles floating-point compares.
    _DEFAULTS = {
        'z':       ('z_offset',                0.0,  0.0005),
        'speed':   ('speed',                   100,  0.5),
        'extrude': ('extrusion',               100,  0.5),
        'fan':     ('fan_speed',               0,    0.5),
        'pa':      ('pressure_advance',        0.0,  0.0001),
        # SCV has no fixed "default" — we treat the value the printer
        # boots with as default. Tracked in self._scv_default if/when
        # we read a stable value. Until then, never highlight green.
        'scv':     ('square_corner_velocity',  None, 0.05),
    }

    def _refresh_value(self, kind):
        entry = self.value_lbls.get(kind)
        if not entry:
            return
        lbl, unit, fmt = entry
        attr, default, tol = self._DEFAULTS.get(kind, (None, None, 0))
        val = getattr(self, attr) if attr else 0
        if default is None:
            is_default = True   # never highlight (e.g. SCV)
        else:
            try:
                is_default = abs(float(val) - float(default)) < tol
            except Exception:
                is_default = True
        col = WHITE if is_default else GREEN
        # Same xx-large/medium pair as the initial render — see _build_card.
        lbl.set_markup(
            f'<span size="xx-large" weight="bold" color="{col}">'
            f'{fmt(val)}</span>'
            f'<span size="medium" color="{SUBTEXT}"> {unit}</span>')

    # ===========================================================
    # DELTA SELECTION (step pills)
    # ===========================================================
    # Map kind → attribute that holds the currently-selected delta.
    _DELTA_ATTR = {
        'z':       'z_delta',
        'speed':   's_delta',
        'extrude': 'e_delta',
        'fan':     'f_delta',
        'pa':      'p_delta',
        'scv':     'v_delta',
    }

    def _refresh_delta_selection(self, kind):
        cur = getattr(self, self._DELTA_ATTR[kind])
        for d, btn in self.delta_btns[kind].items():
            self._apply_css(btn,
                CSS_PILL_SELECTED if d == cur else CSS_PILL)

    def _on_delta_pick(self, w, kind, d):
        setattr(self, self._DELTA_ATTR[kind], d)
        self._refresh_delta_selection(kind)

    # ===========================================================
    # ACTIONS — Z baby step / speed / extrusion
    # ===========================================================
    def _on_z_step(self, w, direction):
        delta = float(self.z_delta)
        if direction == "+":
            self.z_offset += delta
        else:
            self.z_offset -= delta
        self._send_gcode(
            f"SET_GCODE_OFFSET Z_ADJUST={direction}{self.z_delta} MOVE=1")
        self._refresh_value('z')

    def _on_z_reset(self, w):
        self.z_offset = 0.0
        self._send_gcode("SET_GCODE_OFFSET Z=0 MOVE=1")
        self._refresh_value('z')

    def _on_speed_step(self, w, direction):
        d = int(self.s_delta)
        if direction == "+":
            self.speed += d
        else:
            self.speed -= d
        self.speed = max(1, self.speed)
        self._send_gcode(KlippyGcodes.set_speed_rate(self.speed))
        self._refresh_value('speed')

    def _on_speed_reset(self, w):
        self.speed = 100
        self._send_gcode(KlippyGcodes.set_speed_rate(self.speed))
        self._refresh_value('speed')

    def _on_extrude_step(self, w, direction):
        d = int(self.e_delta)
        if direction == "+":
            self.extrusion += d
        else:
            self.extrusion -= d
        self.extrusion = max(1, self.extrusion)
        self._send_gcode(KlippyGcodes.set_extrusion_rate(self.extrusion))
        self._refresh_value('extrude')

    def _on_extrude_reset(self, w):
        self.extrusion = 100
        self._send_gcode(KlippyGcodes.set_extrusion_rate(self.extrusion))
        self._refresh_value('extrude')

    # ─── Fan (part-cooling) ────────────────────────────────────
    # Klipper M106 takes S0..255. We work in percent and convert.
    def _on_fan_step(self, w, direction):
        d = int(self.f_delta)
        if direction == "+":
            self.fan_speed += d
        else:
            self.fan_speed -= d
        self.fan_speed = max(0, min(100, self.fan_speed))
        s = int(round(self.fan_speed * 255 / 100))
        if s > 0:
            self._send_gcode(f"M106 S{s}")
        else:
            self._send_gcode("M107")
        self._refresh_value('fan')

    def _on_fan_reset(self, w):
        self.fan_speed = 0
        self._send_gcode("M107")
        self._refresh_value('fan')

    # ─── Pressure Advance (per-extruder) ───────────────────────
    def _on_pa_step(self, w, direction):
        d = float(self.p_delta)
        if direction == "+":
            self.pressure_advance += d
        else:
            self.pressure_advance -= d
        # Clamp to a sane envelope — negative PA is nonsense and large
        # positive values are usually a misclick.
        self.pressure_advance = max(0.0, min(2.0, self.pressure_advance))
        self._send_gcode(
            f"SET_PRESSURE_ADVANCE ADVANCE={self.pressure_advance:.4f}")
        self._refresh_value('pa')

    def _on_pa_reset(self, w):
        # Reset to the value Klipper started with (captured first time
        # process_update reports it). 0.0 is a common default but not
        # universal — capturing initial keeps reset useful.
        if hasattr(self, '_pa_default'):
            self.pressure_advance = self._pa_default
        else:
            self.pressure_advance = 0.0
        self._send_gcode(
            f"SET_PRESSURE_ADVANCE ADVANCE={self.pressure_advance:.4f}")
        self._refresh_value('pa')

    # ─── Square Corner Velocity ────────────────────────────────
    def _on_scv_step(self, w, direction):
        d = float(self.v_delta)
        if direction == "+":
            self.square_corner_velocity += d
        else:
            self.square_corner_velocity -= d
        self.square_corner_velocity = max(0.5, min(50.0,
                                                    self.square_corner_velocity))
        self._send_gcode(
            f"SET_VELOCITY_LIMIT SQUARE_CORNER_VELOCITY="
            f"{self.square_corner_velocity:.2f}")
        self._refresh_value('scv')

    def _on_scv_reset(self, w):
        if hasattr(self, '_scv_default'):
            self.square_corner_velocity = self._scv_default
        else:
            self.square_corner_velocity = 5.0
        self._send_gcode(
            f"SET_VELOCITY_LIMIT SQUARE_CORNER_VELOCITY="
            f"{self.square_corner_velocity:.2f}")
        self._refresh_value('scv')

    def _send_gcode(self, script):
        try:
            self._screen._ws.klippy.gcode_script(script)
        except Exception as e:
            logging.exception("gcode send failed: %s", e)

    # ===========================================================
    # LIVE UPDATES
    # ===========================================================
    def process_update(self, action, data):
        if action != "notify_status_update":
            return

        gm = data.get("gcode_move") or {}
        if "homing_origin" in gm:
            try:
                self.z_offset = float(gm["homing_origin"][2])
            except Exception:
                pass
            self._refresh_value('z')
        if "speed_factor" in gm:
            try:
                self.speed = round(float(gm["speed_factor"]) * 100)
            except Exception:
                pass
            self._refresh_value('speed')
        if "extrude_factor" in gm:
            try:
                self.extrusion = round(float(gm["extrude_factor"]) * 100)
            except Exception:
                pass
            self._refresh_value('extrude')

        # Part-cooling fan — Klipper exposes via [fan] object as `speed`
        # in 0.0..1.0. Some configs name it "fan_generic <name>" — those
        # we ignore here (those are chamber/hotend coolers, not part fan).
        fan = data.get("fan") or {}
        if "speed" in fan:
            try:
                self.fan_speed = int(round(float(fan["speed"]) * 100))
            except Exception:
                pass
            self._refresh_value('fan')

        # Pressure Advance — lives on the active extruder object.
        ext = data.get("extruder") or {}
        if "pressure_advance" in ext:
            try:
                self.pressure_advance = float(ext["pressure_advance"])
                # Capture the first reported value as the "default" so
                # reset returns to whatever printer.cfg set, not 0.
                if not hasattr(self, '_pa_default'):
                    self._pa_default = self.pressure_advance
            except Exception:
                pass
            self._refresh_value('pa')

        # Square Corner Velocity — exposed on toolhead object.
        th = data.get("toolhead") or {}
        if "square_corner_velocity" in th:
            try:
                self.square_corner_velocity = float(th["square_corner_velocity"])
                if not hasattr(self, '_scv_default'):
                    self._scv_default = self.square_corner_velocity
            except Exception:
                pass
            self._refresh_value('scv')

    # ===========================================================
    # CSS HELPER
    # ===========================================================
    @staticmethod
    def _apply_css(widget, css_str):
        try:
            p = Gtk.CssProvider()
            p.load_from_data(css_str.encode())
            widget.get_style_context().add_provider(
                p, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        except Exception:
            pass
