"""
3DISM QALAM - Filament Panel
Bambu-lab inspired, green-on-black, clean cards. Matches qalam_home.py.

Replaces the default 'extrude' panel for filament Load / Unload / Extrude /
Retract with:
  - Material selector (PLA / PETG / ABS) that drives the macro TEMP param.
  - 2x2 action grid styled as cards.
  - Distance + Speed picker for manual Extrude / Retract.
  - A dedicated full-area "operation" view that takes over during
    LOAD_FILAMENT / UNLOAD_FILAMENT so the user always sees what's
    happening (HEATING -> LOADING -> COMPLETE) with live temp + phase
    progress fed by the macro's own `action_respond_info` messages.
Copyright (C) 2026  3DISM
"""

import json as _json
import logging
import time as _time
import urllib.request as _urlreq

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib, Pango
from ks_includes.screen_panel import ScreenPanel

# ----- Design language (matches qalam_home.py) ------------------------------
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

CSS_CARD_SELECTED = (
    f"button {{"
    f"  background: {CARD_BG};"
    f"  border: 2px solid {GREEN};"
    f"  border-radius: 12px;"
    f"  padding: 3px;"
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

# ----- Defaults / Material profiles -----------------------------------------
# These match the qalam_filament.cfg macro defaults; users can still pick
# a non-listed material via Custom (future). For now: 3 baked options.
MATERIALS = [
    # (name, load temp, unload temp)
    ("PLA",  215, 215),
    ("PETG", 235, 230),
    ("ABS",  245, 230),
]
DEFAULT_MATERIAL = "ABS"

# Distance options for manual Extrude / Retract
DISTANCES = [5, 10, 25, 50]
SPEEDS    = [1, 2, 5, 10]   # mm/s
DEFAULT_DISTANCE = 10
DEFAULT_SPEED    = 2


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
        title = title or _("Filament")
        super().__init__(screen, title)

        # State
        self.material = DEFAULT_MATERIAL
        self.distance = DEFAULT_DISTANCE
        self.speed    = DEFAULT_SPEED
        self.update_timer = None

        # Operation state
        self.op_active   = False
        self.op_kind     = None     # "LOAD" or "UNLOAD"
        self.op_started_at = 0.0    # 3DISM: grace window before trusting "idle"
        self.op_target_t = 0
        self.op_phase    = ""
        self.op_started_heating_only = True   # before macro starts moving
        self.op_done     = False

        # Widget refs
        self.labels   = {}
        self.material_btns = {}
        self.dist_btns     = {}
        self.speed_btns    = {}
        self.action_btns   = {}

        # ─── BEZEL-CLIP FIX (2026-05-10) — see notes in _build_action_grid ─
        # Two changes against upstream KS make the panel fit the
        # 1024×600 BTT-HDMI5 LCD's ~496-px content slot:
        #
        #   1. Gtk.Stack with homogeneous off — by default Stack requests
        #      max(all-children) height. operation_view is taller than
        #      main_view, so the panel was reserving operation_view's
        #      height while only main_view was visible. Disabling
        #      vhomogeneous/hhomogeneous makes Stack report visible
        #      child's height only.
        #   2. Custom compact buttons in the action grid (NOT
        #      self._gtk.Button) — KS factory icons are sized at
        #      img_scale = font_size×2 ≈ 60 px, which forced each button
        #      to ~95 px natural height regardless of set_size_request.
        #      Halving the icon scale drops button natural height to
        #      ~55 px and lets the action grid fit.
        #
        # Combined: panel total minreq dropped 509 → 377 px, well under
        # the 496 px content slot. Verified via size-allocate trace.
        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(200)
        self.stack.set_vhomogeneous(False)
        self.stack.set_hhomogeneous(False)
        self.stack.set_interpolate_size(False)

        self.stack.add_named(self._build_main_view(),      "main")
        self.stack.add_named(self._build_operation_view(), "operation")
        self.stack.set_visible_child_name("main")

        # status_bar is a sibling of stack (not inside it) so it persists
        # across both main and operation views and gets its own
        # allocation independent of stack's child negotiation.
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                        hexpand=True, vexpand=True)
        outer.pack_start(self.stack, True, True, 0)
        outer.pack_end(self._build_status_bar(), False, False, 0)
        self.content.add(outer)

        # ─── HIDE KS TITLEBAR ON THIS PANEL ─────────────────────────────
        # The KS top titlebar (small Hotend/Bed temp display + panel title
        # + clock) duplicates info already shown in our temp_row pills,
        # and eats ~75 px of vertical real estate. We hide it on map (when
        # this panel becomes visible) and restore on unmap (when user
        # navigates away) so other panels still get the standard titlebar.
        self.content.connect("map",   self._on_panel_show)
        self.content.connect("unmap", self._on_panel_hide)

    def _on_panel_show(self, *_):
        try:
            self._screen.base_panel.titlebar.set_visible(False)
        except Exception:
            pass

    def _on_panel_hide(self, *_):
        try:
            self._screen.base_panel.titlebar.set_visible(True)
        except Exception:
            pass

    # ===========================================================
    # MAIN VIEW
    # ===========================================================
    def _build_main_view(self):
        # ──────────────────────────────────────────────────────────────────
        # LCD CONTENT-AREA BUDGET (1024×600 BTT-HDMI5, our fleet standard):
        #
        #   Frame buffer        : 1024 × 600 px
        #   KS titlebar (top)   :  ~75 px (font_size*2 + margin_top=self._scaled_h(18) patch)
        #   KS action_bar (left): ~75 px wide, vertical (back/home/.../power)
        #   Effective content   :   949 wide × 525 tall
        #
        # SAFETY MARGIN: leave 12 px at bottom. Real usable: ~510 px tall.
        # Every qalam_*.py panel is expected to fit content within that
        # envelope. Status / footer rows pinned with `pack_end` to anchor
        # to the bottom edge so any slack falls between rows, not below.
        # ──────────────────────────────────────────────────────────────────
        # margin_bottom=self._scaled_h(2) (was 8) — outer now owns the bezel padding via
        # explicit margin_bottom=self._scaled_h(30); main_view doesn't need its own.
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2,
                      margin_start=self._scaled_w(6), margin_end=self._scaled_w(6),
                      margin_top=self._scaled_h(4), margin_bottom=self._scaled_h(2),
                      hexpand=True, vexpand=True)

        box.pack_start(self._build_temp_row(),         False, False, 0)
        box.pack_start(self._build_material_row(),     False, False, 0)
        box.pack_start(self._build_action_grid(),      True,  True,  0)
        box.pack_start(self._build_dist_speed_row(),   False, False, 0)
        # status_bar moved to outer (sibling of stack) — see __init__ comment
        return box

    # ----- temp row (shared style with home) -------------------
    def _build_temp_row(self):
        row = Gtk.Box(spacing=6, homogeneous=True)
        for key, icon, name in [
            ("hotend", "extruder", "Hotend"),
            ("bed",    "bed",      "Bed"),
        ]:
            btn = Gtk.Button()
            btn.connect("clicked", lambda *_: self._screen.show_panel(
                "temperature", _("Temperature")))
            # Bigger, more readable temp cells (was 2px 8px padding).
            # min-height 70 + larger font on the value gives a comfortable
            # tap target and makes the temp readable from across the room.
            self._apply_css(btn,
                f"button {{ background: {CARD_BG};"
                f" border: 1px solid {CARD_BORDER};"
                f" border-radius: 12px; padding: 8px 14px;"
                f" min-height: 70px; }}"
                f" button:active {{ background: {CARD_BG_HI}; }}")
            inner = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER)
            img = self._gtk.Image(icon, self._gtk.img_scale * 0.8,
                                  self._gtk.img_scale * 0.8)
            inner.pack_start(img, False, False, 0)
            lbl = Gtk.Label()
            lbl.set_markup(
                f'<span size="medium" color="{DIM}">{name} </span>'
                f'<span size="x-large" color="{WHITE}"><b>--</b></span>')
            inner.pack_start(lbl, False, False, 0)
            btn.add(inner)
            self.labels[f'{key}_lbl'] = lbl
            row.pack_start(btn, True, True, 0)
        return row

    # ----- material selector ----------------------------------
    def _build_material_row(self):
        wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)

        title = Gtk.Label()
        title.set_markup(
            f'<span size="x-small" color="{SUBTEXT}">Material</span>')
        title.set_halign(Gtk.Align.START)
        title.set_margin_start(8)
        title.set_margin_top(2)
        wrap.pack_start(title, False, False, 0)

        row = Gtk.Box(spacing=4, homogeneous=True,
                      margin_start=self._scaled_w(6), margin_end=self._scaled_w(6))
        for name, _ltemp, _utemp in MATERIALS:
            btn = Gtk.Button()
            inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                            spacing=0, halign=Gtk.Align.CENTER)
            top = Gtk.Label()
            top.set_markup(f'<b>{name}</b>')
            sub = Gtk.Label()
            sub.set_markup(
                f'<span size="x-small" color="{SUBTEXT}">'
                f'{_ltemp}°C</span>')
            inner.pack_start(top, False, False, 0)
            inner.pack_start(sub, False, False, 0)
            btn.add(inner)
            btn.connect("clicked", self._on_material, name)
            row.pack_start(btn, True, True, 0)
            self.material_btns[name] = btn
        wrap.pack_start(row, False, False, 0)

        # Apply initial selected styling
        self._refresh_material_selection()
        return wrap

    def _refresh_material_selection(self):
        for name, btn in self.material_btns.items():
            self._apply_css(btn,
                CSS_PILL_SELECTED if name == self.material else CSS_PILL)

    def _on_material(self, w, name):
        self.material = name
        self._refresh_material_selection()

    # ----- action grid (2x2) -----------------------------------
    def _build_action_grid(self):
        grid = Gtk.Grid(row_homogeneous=True, column_homogeneous=True,
                        row_spacing=4, column_spacing=4,
                        hexpand=True, vexpand=True,
                        margin_top=self._scaled_h(2), margin_bottom=self._scaled_h(2),    # was 4,4 — saves 4px
                        margin_start=self._scaled_w(2), margin_end=self._scaled_w(2))

        # icon, label, callback, col, row
        actions = [
            ("arrow-down",  _("Load"),    self._on_load,    0, 0),
            ("arrow-up",    _("Unload"),  self._on_unload,  1, 0),
            ("extrude",     _("Extrude"), self._on_extrude, 0, 1),
            ("retract",     _("Retract"), self._on_retract, 1, 1),
        ]
        for icon, label, cb, col, row in actions:
            # Custom compact button (NOT self._gtk.Button(icon,label)).
            # The KS factory uses self._gtk.img_scale (font_size×2 ≈ 60px)
            # for the icon, forcing the button's natural-height to ~95px.
            # We build manually with img_scale×0.7 (~42px) — gives a
            # readable, comfortable touch target while still leaving
            # enough vertical headroom in the panel (the KS titlebar is
            # also hidden on this panel, freeing more space).
            btn = Gtk.Button()
            inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                            spacing=4, halign=Gtk.Align.CENTER)
            img = self._gtk.Image(icon,
                                   self._gtk.img_scale * 0.7,
                                   self._gtk.img_scale * 0.7)
            inner.pack_start(img, False, False, 0)
            lbl = Gtk.Label()
            lbl.set_markup(f'<span size="large" weight="bold">{label}</span>')
            inner.pack_start(lbl, False, False, 0)
            btn.add(inner)
            btn.connect("clicked", cb)
            btn.set_hexpand(True)
            btn.set_vexpand(False)
            self._apply_css(btn, CSS_CARD)
            self.action_btns[label] = btn
            grid.attach(btn, col, row, 1, 1)
        return grid

    # ----- distance + speed strip ------------------------------
    def _build_dist_speed_row(self):
        wrap = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                       spacing=8, homogeneous=True,
                       margin_start=self._scaled_w(4), margin_end=self._scaled_w(4))

        # Distance (mm)
        dbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        dl = Gtk.Label()
        dl.set_markup(
            f'<span size="x-small" color="{SUBTEXT}">Distance (mm)</span>')
        dl.set_halign(Gtk.Align.START)
        dbox.pack_start(dl, False, False, 0)
        drow = Gtk.Box(spacing=2, homogeneous=True)
        for d in DISTANCES:
            btn = Gtk.Button(label=str(d))
            btn.connect("clicked", self._on_distance, d)
            drow.pack_start(btn, True, True, 0)
            self.dist_btns[d] = btn
        dbox.pack_start(drow, False, False, 0)

        # Speed (mm/s)
        sbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        sl = Gtk.Label()
        sl.set_markup(
            f'<span size="x-small" color="{SUBTEXT}">Speed (mm/s)</span>')
        sl.set_halign(Gtk.Align.START)
        sbox.pack_start(sl, False, False, 0)
        srow = Gtk.Box(spacing=2, homogeneous=True)
        for s in SPEEDS:
            btn = Gtk.Button(label=str(s))
            btn.connect("clicked", self._on_speed, s)
            srow.pack_start(btn, True, True, 0)
            self.speed_btns[s] = btn
        sbox.pack_start(srow, False, False, 0)

        wrap.pack_start(dbox, True, True, 0)
        wrap.pack_start(sbox, True, True, 0)

        self._refresh_dist_speed_selection()
        return wrap

    def _refresh_dist_speed_selection(self):
        for d, btn in self.dist_btns.items():
            self._apply_css(btn,
                CSS_PILL_SELECTED if d == self.distance else CSS_PILL)
        for s, btn in self.speed_btns.items():
            self._apply_css(btn,
                CSS_PILL_SELECTED if s == self.speed else CSS_PILL)

    def _on_distance(self, w, d):
        self.distance = d
        self._refresh_dist_speed_selection()

    def _on_speed(self, w, s):
        self.speed = s
        self._refresh_dist_speed_selection()

    # ----- status bar ------------------------------------------
    def _build_status_bar(self):
        # margin_bottom=self._scaled_h(4) here + 8 on outer box = 12 px clearance from the
        # absolute bottom edge of the LCD. Anti-aliased text rendering can
        # extend ~3 px past the strict glyph bbox, plus some BTT-HDMI5
        # panels crop the last 1-2 rows behind the bezel; 12 px absorbs both.
        bar = Gtk.Box(spacing=6, margin_start=self._scaled_w(6), margin_end=self._scaled_w(10),
                      margin_top=self._scaled_h(2), margin_bottom=self._scaled_h(4))
        self.labels['state'] = Gtk.Label()
        self.labels['state'].set_markup(
            f'<span color="{GREEN}">●</span>  '
            f'<span size="small" color="{WHITE}">Ready</span>')
        bar.pack_start(self.labels['state'], False, False, 0)

        bar.pack_start(Gtk.Label(hexpand=True), True, True, 0)

        self.labels['filament'] = Gtk.Label()
        self.labels['filament'].set_markup(
            f'<span size="small" color="{DIM}">Filament: --</span>')
        bar.pack_end(self.labels['filament'], False, False, 0)
        return bar

    # ===========================================================
    # OPERATION VIEW (heating + loading progress)
    # ===========================================================
    def _build_operation_view(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10,
                      margin_start=self._scaled_w(24), margin_end=self._scaled_w(24),
                      margin_top=self._scaled_h(20), margin_bottom=self._scaled_h(20),
                      hexpand=True, vexpand=True,
                      halign=Gtk.Align.FILL, valign=Gtk.Align.FILL)

        # Big phase title (HEATING EXTRUDER / LOADING FILAMENT / etc.)
        self.labels['op_title'] = Gtk.Label()
        self.labels['op_title'].set_markup(
            f'<span size="xx-large" weight="bold" color="{GREEN}">'
            f'STARTING…</span>')
        self.labels['op_title'].set_halign(Gtk.Align.CENTER)
        box.pack_start(self.labels['op_title'], False, False, 0)

        # Material banner
        self.labels['op_material'] = Gtk.Label()
        self.labels['op_material'].set_markup(
            f'<span size="medium" color="{SUBTEXT}">'
            f'-- @ --°C</span>')
        self.labels['op_material'].set_halign(Gtk.Align.CENTER)
        box.pack_start(self.labels['op_material'], False, False, 0)

        # Big current/target temp readout (the "is it actually doing
        # something?" reassurance — ticks up every second).
        temp_card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                            halign=Gtk.Align.CENTER)
        self._apply_css(temp_card,
            f"box {{ background: {CARD_BG};"
            f" border: 2px solid {CARD_BORDER};"
            f" border-radius: 16px; padding: 12px 28px; }}")
        self.labels['op_temp'] = Gtk.Label()
        self.labels['op_temp'].set_markup(
            f'<span size="42000" weight="bold" color="{WHITE}">--°/--°</span>')
        self.labels['op_temp'].set_halign(Gtk.Align.CENTER)
        temp_card.pack_start(self.labels['op_temp'], False, False, 0)
        box.pack_start(temp_card, False, False, 0)

        # Progress bar (heating % during heat phase, then phase % during macro)
        self.labels['op_progress'] = Gtk.ProgressBar()
        self.labels['op_progress'].set_show_text(True)
        self.labels['op_progress'].set_text("Preparing…")
        self.labels['op_progress'].set_margin_start(20)
        self.labels['op_progress'].set_margin_end(20)
        box.pack_start(self.labels['op_progress'], False, False, 6)

        # Bottom: prominent live phase status text. This is the "what's
        # happening right now" line and it updates from the
        # QALAM_FILAMENT_STATE.phase_text variable on every poll tick.
        # No static "please wait" hint — that just teaches users to
        # ignore the bottom of the screen.
        phase_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                             halign=Gtk.Align.FILL, valign=Gtk.Align.END,
                             margin_top=self._scaled_h(10))
        self._apply_css(phase_card,
            f"box {{ background: {CARD_BG};"
            f" border: 1px solid {CARD_BORDER};"
            f" border-radius: 12px; padding: 14px 18px; }}")

        self.labels['op_phase'] = Gtk.Label()
        self.labels['op_phase'].set_markup(
            f'<span size="large" weight="bold" color="{WHITE}">'
            f'Starting…</span>')
        self.labels['op_phase'].set_halign(Gtk.Align.CENTER)
        self.labels['op_phase'].set_line_wrap(True)
        self.labels['op_phase'].set_justify(Gtk.Justification.CENTER)
        phase_card.pack_start(self.labels['op_phase'], False, False, 0)

        box.pack_end(phase_card, False, False, 0)
        # spacer above the phase card to push it to the bottom
        box.pack_start(Gtk.Label(hexpand=True, vexpand=True),
                       True, True, 0)

        return box

    def _switch_to_operation(self, kind, target_temp):
        self.op_active   = True
        self.op_started_at = _time.time()
        self.op_kind     = kind
        self.op_target_t = target_temp
        self.op_phase    = ""
        self.op_started_heating_only = True
        self.op_done     = False

        # Title + material — actual title, progress and phase line will
        # be driven by _poll_op_state() from QALAM_FILAMENT_STATE on the
        # very next tick (within ~1 s). For the brief moment before that,
        # show a sensible initial state so the screen is never blank.
        self.labels['op_title'].set_markup(
            f'<span size="xx-large" weight="bold" color="{GREEN}">'
            f'HEATING EXTRUDER</span>')
        self.labels['op_material'].set_markup(
            f'<span size="medium" color="{SUBTEXT}">'
            f'{self.material} @ {target_temp}°C</span>')
        self.labels['op_phase'].set_markup(
            f'<span size="large" weight="bold" color="{WHITE}">'
            f'heating extruder to {target_temp}°C</span>')
        self.labels['op_progress'].set_fraction(0.0)
        self.labels['op_progress'].set_text("Heating…")
        self._update_op_temp_now()

        self.stack.set_visible_child_name("operation")

    def _update_op_temp_now(self):
        try:
            cur = float(self._printer.get_stat("extruder", "temperature"))
        except Exception:
            cur = 0.0
        tgt = self.op_target_t

        # Color the current temp green once we've reached target
        col = GREEN if cur >= tgt - 2 else WHITE
        self.labels['op_temp'].set_markup(
            f'<span size="42000" weight="bold" color="{col}">'
            f'{cur:.0f}°/{tgt}°</span>')

        # Heating-phase progress: fraction = current/target (start temp ignored,
        # rough but visually convincing). Once heat is reached we'll switch
        # the bar over to phase progress on the next macro respond_info.
        if self.op_started_heating_only and tgt > 0:
            frac = max(0.0, min(1.0, cur / tgt))
            self.labels['op_progress'].set_fraction(frac)
            self.labels['op_progress'].set_text(
                f"Heating  {cur:.0f}° / {tgt}°  ({int(frac*100)}%)")

    def _switch_to_main(self):
        self.op_active = False
        self.stack.set_visible_child_name("main")

    # ===========================================================
    # ACTIONS
    # ===========================================================
    def _material_load_temp(self):
        for name, lt, _ in MATERIALS:
            if name == self.material:
                return lt
        return 240

    def _material_unload_temp(self):
        for name, _, ut in MATERIALS:
            if name == self.material:
                return ut
        return 220

    def _on_load(self, w):
        if self._refuse_during_print():
            return
        t = self._material_load_temp()
        self._switch_to_operation("LOAD", t)
        self._send_gcode(f"LOAD_FILAMENT TEMP={t}")

    def _on_unload(self, w):
        if self._refuse_during_print():
            return
        t = self._material_unload_temp()
        self._switch_to_operation("UNLOAD", t)
        self._send_gcode(f"UNLOAD_FILAMENT TEMP={t}")

    def _on_extrude(self, w):
        if self._refuse_during_print():
            return
        # Manual extrude: short move at chosen speed/distance. If hotend cold,
        # warn the user (don't silently start heating — short extrudes are
        # meant to be quick maintenance).
        if not self._hotend_hot_enough():
            self._screen.show_popup_message(
                _("Hotend is cold. Use Load (which heats first) "
                  "or set a target temperature."))
            return
        self._send_gcode("M83")
        self._send_gcode(
            f"G1 E{self.distance} F{self.speed * 60}")

    def _on_retract(self, w):
        if self._refuse_during_print():
            return
        if not self._hotend_hot_enough():
            self._screen.show_popup_message(
                _("Hotend is cold. Use Unload (which heats first) "
                  "or set a target temperature."))
            return
        self._send_gcode("M83")
        self._send_gcode(
            f"G1 E-{self.distance} F{self.speed * 60}")

    # ----- helpers ---------------------------------------------
    def _refuse_during_print(self):
        st = self._printer.state
        if st == "printing":
            self._screen.show_popup_message(
                _("Cannot run filament operation during a print. "
                  "Pause the print first."))
            return True
        return False

    def _hotend_hot_enough(self):
        try:
            t = float(self._printer.get_stat("extruder", "temperature"))
            min_t = float(self._printer.config["extruder"].get(
                "min_extrude_temp", 170))
            return t >= min_t
        except Exception:
            return False

    def _send_gcode(self, script):
        try:
            self._screen._ws.klippy.gcode_script(script)
        except Exception as e:
            logging.exception("gcode send failed: %s", e)

    # ===========================================================
    # LIVE UPDATES
    # ===========================================================
    def activate(self):
        # 3DISM: sync the view to the printer's real state immediately on
        # entry, so re-opening the panel can never show a stale sequence.
        try:
            self._poll_op_state()
        except Exception as e:
            logging.debug("qalam_filament: activate sync failed: %s", e)
        if self.update_timer is None:
            self.update_timer = GLib.timeout_add_seconds(1, self._tick)

    def deactivate(self):
        if self.update_timer is not None:
            GLib.source_remove(self.update_timer)
            self.update_timer = None

    def _tick(self):
        self._refresh_temps()
        self._refresh_state()
        self._refresh_filament_sensor()
        # 3DISM: poll unconditionally -- the panel must mirror printer state
        # even when it thinks nothing is running (op finished while hidden,
        # or was started from the console / Mainsail).
        self._poll_op_state()
        if self.op_active:
            self._update_op_temp_now()
        return True

    # ----- read live state from QALAM_FILAMENT_STATE on every tick ------
    def _poll_op_state(self):
        """Pull progress out of [gcode_macro QALAM_FILAMENT_STATE] and
        drive the operation view from it. Replaces the old M118-based
        flow that had to fight Klipper's `echo:` prefixing AND triggered
        KlipperScreen's top-of-screen toast notifications.

        We query moonraker's HTTP endpoint directly rather than going
        through self._printer.get_stat(...). Reason: KlipperScreen's
        ws_subscribe() (in screen.py) hardcodes a fixed list of objects
        it subscribes to, and `gcode_macro *` is NOT in it — so the
        KlipperScreen-side cache for our state macro never updates.
        Direct HTTP query is on localhost, takes <10 ms, always fresh.
        """
        try:
            with _urlreq.urlopen(
                "http://127.0.0.1:7125/printer/objects/query"
                "?gcode_macro%20QALAM_FILAMENT_STATE",
                timeout=1.0,
            ) as resp:
                data = _json.load(resp)
            st = data["result"]["status"].get(
                "gcode_macro QALAM_FILAMENT_STATE", {})
        except Exception as e:
            logging.debug("qalam_filament: poll state failed: %s", e)
            return
        if not st:
            return

        try:
            active      = int(st.get("active", 0))
            phase_num   = int(st.get("phase_num", 0))
            phase_total = int(st.get("phase_total", 4)) or 4
            phase_text  = str(st.get("phase_text", "") or "")
            target_temp = float(st.get("target_temp", 0) or 0)
            completed   = int(st.get("completed", 0))
        except (TypeError, ValueError):
            return

        # ---- 3DISM 2026-07-26: SINGLE SOURCE OF TRUTH -------------------
        # active: 0=idle, 1=loading, 2=unloading. Previously the view was
        # driven only by phase_num/completed -- but an IDLE state
        # (phase_num=0, completed=0, exactly what _QALAM_FS_RESET leaves
        # behind) is indistinguishable from "heating", so leaving the panel
        # mid-sequence stranded a fake "HEATING EXTRUDER" screen forever.
        # Now the panel mirrors the printer: operation view iff the macro is
        # really running, main view whenever it is not.
        if active in (1, 2):
            self.op_kind = "LOAD" if active == 1 else "UNLOAD"
            if not self.op_active:
                self.op_active = True
                self.op_done   = False
            if self.stack.get_visible_child_name() != "operation":
                self.stack.set_visible_child_name("operation")
        elif not completed:
            # Truly idle. Ignore briefly right after a button press so the
            # optimistic view isn't yanked away before the macro starts.
            if _time.time() - self.op_started_at < 3.0:
                return
            if self.op_active or self.stack.get_visible_child_name() != "main":
                self.op_active = False
                self.op_done   = False
                self.stack.set_visible_child_name("main")
            return

        # If the macro reported a target temp we didn't already know, sync.
        if target_temp > 0 and int(target_temp) != self.op_target_t:
            self.op_target_t = int(target_temp)

        # ---- title -----------------------------------------------------
        if completed:
            title = "COMPLETE"
        elif phase_num == 0:
            title = "HEATING EXTRUDER"
        else:
            title = ("LOADING FILAMENT" if self.op_kind == "LOAD"
                     else "UNLOADING FILAMENT")
        self.labels['op_title'].set_markup(
            f'<span size="xx-large" weight="bold" color="{GREEN}">'
            f'{title}</span>')

        # ---- progress bar ---------------------------------------------
        if completed:
            self.labels['op_progress'].set_fraction(1.0)
            self.labels['op_progress'].set_text("Done")
        elif phase_num == 0:
            # Heating — fraction = current/target temp.
            try:
                cur = float(self._printer.get_stat("extruder", "temperature"))
            except Exception:
                cur = 0.0
            tgt = max(target_temp, float(self.op_target_t))
            frac = max(0.0, min(1.0, cur / tgt)) if tgt > 0 else 0.0
            self.labels['op_progress'].set_fraction(frac)
            self.labels['op_progress'].set_text(
                f"Heating  {cur:.0f}° / {int(tgt)}°  ({int(frac*100)}%)")
        else:
            frac = phase_num / phase_total if phase_total else 0.0
            self.labels['op_progress'].set_fraction(frac)
            self.labels['op_progress'].set_text(
                f"Step {phase_num} / {phase_total}")

        # ---- the prominent bottom phase line --------------------------
        if completed:
            bottom = phase_text or "Done."
        elif phase_num == 0:
            bottom = phase_text or "heating extruder…"
        else:
            bottom = (f"Step {phase_num}/{phase_total}: "
                      f"{phase_text}" if phase_text
                      else f"Step {phase_num} of {phase_total}")
        self.labels['op_phase'].set_markup(
            f'<span size="large" weight="bold" color="{WHITE}">'
            f'{bottom}</span>')

        # ---- detect completion + auto-return --------------------------
        if completed and not self.op_done:
            self.op_done = True
            GLib.timeout_add_seconds(2, self._switch_to_main_once)

    def _refresh_temps(self):
        self._set_temp("hotend", "Hotend", "extruder")
        self._set_temp("bed",    "Bed",    "heater_bed")

    def _set_temp(self, key, name, device):
        try:
            t   = self._printer.get_stat(device, "temperature")
            tgt = self._printer.get_stat(device, "target")
            if t is None:
                return
            val = (f"{t:.0f}/{tgt:.0f}°"
                   if tgt and tgt > 0 else f"{t:.0f}°")
            # Match initial rendering in _build_temp_row: medium label
            # font + x-large bold value for at-a-glance readability.
            self.labels[f'{key}_lbl'].set_markup(
                f'<span size="medium" color="{DIM}">{name} </span>'
                f'<span size="x-large" color="{WHITE}"><b>{val}</b></span>')
        except Exception:
            pass

    def _refresh_state(self):
        st = self._printer.state
        colors = {"ready": GREEN, "idle": GREEN, "standby": GREEN,
                  "printing": WARN, "paused": "#f97316",
                  "error": ERROR, "shutdown": ERROR}
        c = colors.get(st, DIM)
        name = (st or "unknown").title()
        self.labels['state'].set_markup(
            f'<span color="{c}">●</span>  '
            f'<span size="small" color="{WHITE}">{name}</span>')

    def _refresh_filament_sensor(self):
        sensors = self._printer.get_filament_sensors()
        if not sensors:
            self.labels['filament'].set_markup(
                f'<span size="small" color="{DIM}">Filament: (no sensor)</span>')
            return
        s = sensors[0]
        try:
            present = bool(self._printer.get_stat(s, "filament_detected"))
            txt = "Detected" if present else "Empty"
            col = GREEN if present else WARN
            self.labels['filament'].set_markup(
                f'<span size="small" color="{DIM}">Filament: </span>'
                f'<span size="small" color="{col}">{txt}</span>')
        except Exception:
            pass

    # ===========================================================
    # KLIPPY EVENT STREAM
    # ===========================================================
    # The operation view is driven by polling QALAM_FILAMENT_STATE in
    # _poll_op_state(); the only thing we want from the websocket
    # notifications here is to bump the temp readout the moment Klipper
    # publishes a new extruder reading (smoother than waiting for the
    # 1-second tick).
    def process_update(self, action, data):
        if action == "notify_status_update":
            if "extruder" in data and self.op_active:
                self._update_op_temp_now()
            return

    def _switch_to_main_once(self):
        self._switch_to_main()
        return False   # cancel the GLib.timeout

    # ===========================================================
    # CSS HELPER (matches qalam_home.py style)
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
