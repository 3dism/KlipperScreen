# -*- coding: utf-8 -*-
"""
3DISM QALAM - Job Status Panel (themed drop-in replacement)
Bambu-lab inspired, green-on-black, clean cards. Matches qalam_home.py /
qalam_filament.py / qalam_move.py / fine_tune.py.

Replaces the default KlipperScreen 'job_status' panel. Preserves the
KlipperScreen-side contract:
  - same class name (Panel) at the same module path
  - same public methods that screen.py / printer.py call into
    (process_update, activate, deactivate, set_state,
     show_file_thumbnail, _update_file_metadata, ...)
  - same gcode actions on the action buttons (pause / resume / cancel /
    fine_tune / control submenu / restart / save_z / main_menu)

Layout (1024 x 600 landscape):
  ┌──────────────────────────────────────────────────────────────────┐
  │ THUMB │  FILENAME · state badge                                  │
  │ (sqr) │  ╔══════════════════════════╗                            │
  │       │  ║      67%   progress      ║                            │
  │       │  ╚══════════════════════════╝                            │
  │       │  Hotend  Bed  Z   Speed  Flow Fan  (6 facts row)         │
  │       │  Elapsed 12m         Left 1h 48m                         │
  ├──────────────────────────────────────────────────────────────────┤
  │ [Pause/Resume] [Cancel] [Fine Tune] [Settings]                   │
  └──────────────────────────────────────────────────────────────────┘
Copyright (C) 2026  3DISM
"""

import logging
import os
from math import pi, sqrt, trunc
from statistics import median
from time import time

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk, Gdk, Pango
from ks_includes.screen_panel import ScreenPanel
from ks_includes.KlippyGtk import find_widget


# ----- KlipperScreen theme override -----------------------------------------
# Strip the white background that the base KS theme paints onto bare
# Gtk.Label widgets in some states. Class is shared across qalam_*
# panels — registration is idempotent.
#
# 3DISM 2026-05-13: qsize-* point sizes are now computed from the actual
# screen height instead of hardcoded for 1024×600. On 800×480 LCDs the
# original 48/18/12/9/8 pt values made the progress %, action buttons,
# state badge, and layer/height column overflow the right edge.
def _install_theme_overrides_once(screen=None):
    if getattr(_install_theme_overrides_once, "_done", False):
        return
    try:
        sh = getattr(screen, "height", 600) if screen is not None else 600
        # Same compression rule as _scaled_h: 0.875 multiplier on small
        # screens so non-text overhead (padding, borders) gets reclaimed.
        s = 1.0 if sh >= 600 else max(0.65, (sh / 600.0) * 0.875)
        # Round to int and floor at 6pt so xsmall stays readable.
        sz_progress = max(20, int(round(48 * s)))
        sz_large    = max( 9, int(round(18 * s)))
        sz_medium   = max( 8, int(round(12 * s)))
        sz_small    = max( 6, int(round( 9 * s)))
        sz_xsmall   = max( 6, int(round( 8 * s)))
        prov = Gtk.CssProvider()
        # On this GTK 3.24 / Pango build, using `color="..."` in Pango
        # markup paints a low-opacity fill of the foreground colour
        # behind the text. That bg is not removable via CSS or
        # override_background_color. Workaround: don't use Pango colour
        # attributes. Apply text colour with these CSS classes instead.
        # Each qval-* / qsize-* rule explicitly clears bg + shadow as
        # well as setting colour/size, so they win the cascade against
        # any base.css rule even without !important.
        css = (
            "label.qval-orange  { color: #fb923c;"
            "  background-color: transparent; background-image: none;"
            "  box-shadow: none; text-shadow: none; }"
            "label.qval-blue    { color: #38bdf8;"
            "  background-color: transparent; background-image: none;"
            "  box-shadow: none; text-shadow: none; }"
            "label.qval-green   { color: #22c55e;"
            "  background-color: transparent; background-image: none;"
            "  box-shadow: none; text-shadow: none; }"
            "label.qval-white   { color: #e5e7eb;"
            "  background-color: transparent; background-image: none;"
            "  box-shadow: none; text-shadow: none; }"
            "label.qval-subtext { color: #94a3b8;"
            "  background-color: transparent; background-image: none;"
            "  box-shadow: none; text-shadow: none; }"
            "label.qval-warn    { color: #facc15;"
            "  background-color: transparent; background-image: none;"
            "  box-shadow: none; text-shadow: none; }"
            "label.qval-error   { color: #ef4444;"
            "  background-color: transparent; background-image: none;"
            "  box-shadow: none; text-shadow: none; }"
            f"label.qsize-progress {{ font-size: {sz_progress}pt; font-weight: bold; }}"
            f"label.qsize-large    {{ font-size: {sz_large}pt; font-weight: bold; }}"
            f"label.qsize-medium   {{ font-size: {sz_medium}pt; font-weight: bold; }}"
            f"label.qsize-small    {{ font-size: {sz_small}pt; }}"
            f"label.qsize-xsmall   {{ font-size: {sz_xsmall}pt; font-weight: bold; }}"
            "label.qalam-clear-bg,"
            ".qalam-clear-bg label {"
            "  background-color: transparent;"
            "  background-image: none;"
            "  box-shadow: none;"
            "  text-shadow: none;"
            "}"
        )
        prov.load_from_data(css.encode("utf-8"))
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), prov,
            Gtk.STYLE_PROVIDER_PRIORITY_USER)
        _install_theme_overrides_once._done = True
        logging.info("qalam theme overrides: scale=%.2f sizes "
                     "progress=%d large=%d medium=%d small=%d xsmall=%d",
                     s, sz_progress, sz_large, sz_medium, sz_small, sz_xsmall)
    except Exception as e:
        logging.exception("install theme overrides failed: %s", e)


# Map design-language hex codes to the CSS class names defined above.
# Used by helper that swaps colour classes in/out of a label without
# Pango `color="..."` markup (which triggers the stray-bg bug).
_COLOR_CLASS = {
    "#fb923c": "qval-orange",
    "#38bdf8": "qval-blue",
    "#22c55e": "qval-green",
    "#e5e7eb": "qval-white",
    "#94a3b8": "qval-subtext",
    "#facc15": "qval-warn",
    "#ef4444": "qval-error",
}
_ALL_COLOR_CLASSES = list(_COLOR_CLASS.values())


def _set_colored(label, text, color_hex, size_class=None):
    """Set label text + colour class, replacing any prior colour. Avoids
    Pango colour markup entirely (which paints a stray bg of the
    foreground colour behind the text on this GTK build)."""
    label.set_text(text)
    ctx = label.get_style_context()
    for c in _ALL_COLOR_CLASSES:
        if ctx.has_class(c):
            ctx.remove_class(c)
    cls = _COLOR_CLASS.get(color_hex)
    if cls:
        ctx.add_class(cls)
    if size_class:
        # Keep only the requested size class — strip any other qsize-*.
        for c in ("qsize-progress", "qsize-large", "qsize-medium",
                  "qsize-small", "qsize-xsmall"):
            if ctx.has_class(c) and c != size_class:
                ctx.remove_class(c)
        ctx.add_class(size_class)


# ----- Design language ------------------------------------------------------
GREEN       = "#22c55e"
GREEN_DARK  = "#16a34a"
WHITE       = "#e5e7eb"
SUBTEXT     = "#94a3b8"
DIM         = "#555"
WARN        = "#facc15"
ERROR       = "#ef4444"
BLUE        = "#38bdf8"
ORANGE      = "#fb923c"
CARD_BG     = "#1e1e1e"
CARD_BG_HI  = "#2a2a2a"
CARD_BORDER = "#333"

CSS_CARD = (
    f"box {{"
    f"  background: {CARD_BG};"
    f"  border: 1px solid {CARD_BORDER};"
    f"  border-radius: 12px;"
    f"  padding: 6px 8px;"
    f"}}"
)

CSS_THUMB_CARD = (
    f"box {{"
    f"  background: {CARD_BG};"
    f"  border: 1px solid {CARD_BORDER};"
    f"  border-radius: 12px;"
    f"  padding: 4px;"
    f"}}"
)

CSS_BTN_PRIMARY = (
    f"button {{"
    f"  background: {CARD_BG};"
    f"  border: 2px solid {GREEN};"
    f"  border-radius: 12px;"
    f"  padding: 4px;"
    f"  color: {GREEN};"
    f"}}"
    f" button:active {{ background: {CARD_BG_HI}; }}"
)

CSS_BTN_DANGER = (
    f"button {{"
    f"  background: {CARD_BG};"
    f"  border: 2px solid {ERROR};"
    f"  border-radius: 12px;"
    f"  padding: 4px;"
    f"  color: {ERROR};"
    f"}}"
    f" button:active {{ background: {CARD_BG_HI}; }}"
)

CSS_BTN_NEUTRAL = (
    f"button {{"
    f"  background: {CARD_BG};"
    f"  border: 1px solid {CARD_BORDER};"
    f"  border-radius: 12px;"
    f"  padding: 4px;"
    f"  color: {WHITE};"
    f"}}"
    f" button:active {{ background: {CARD_BG_HI}; }}"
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


    def __init__(self, screen, title):
        title = title or _("Job Status")
        super().__init__(screen, title)
        _install_theme_overrides_once(screen)

        # ------- State (same names + types as the original where possible)
        self.thumb_dialog = None
        self.pos_z = 0.0
        self.extrusion = 100
        self.speed_factor = 1.0
        self.speed = 100
        self.req_speed = 0
        self.oheight = 0.0
        self.current_extruder = None
        self.fila_section = pi * ((1.75 / 2) ** 2)
        self.filename_label = {'complete': "Filename"}
        self.filename = ""
        self.prev_pos = None
        self.prev_gpos = None
        self.can_close = False
        self.flow_timeout = None
        self.animation_timeout = None
        self.file_metadata = {}
        self.fans = {}
        self.state = "standby"
        self.timeleft_type = "auto"
        self.progress = 0.0
        self.zoffset = 0.0
        self.flowrate = 0.0
        self.vel = 0.0
        self.flowstore = []
        # Tracks whether we already prompted to save the z-offset for this
        # job. Reset every time we re-enter printing/paused so the prompt
        # fires once per finished job, never spuriously twice.
        self._zoffset_prompt_shown = False
        self.mm = _("mm")
        self.mms = _("mm/s")
        self.mms3 = _("mm³/s")

        # Hotend/bed display strings — updated by process_update
        self.hotend_temp = "--"
        self.hotend_target = "--"
        self.bed_temp = "--"
        self.bed_target = "--"

        # Discover fan list (same logic as upstream)
        for fan in self._printer.get_fans():
            if fan == "fan":
                name = ""
            elif fan.startswith("fan_generic"):
                name = " ".join(fan.split(" ")[1:])[:1].upper() + ":"
                if name.startswith("_"):
                    continue
            else:
                continue
            self.fans[fan] = {"name": name, "speed": "-"}

        # Widget refs grouped by purpose
        self.lbl = {}      # plain-text fact labels
        self.btn = {}      # action buttons (pause/cancel/etc.)
        self.thumb_image = None
        self.progress_da = None
        self.action_grid = None
        self.buttons = {}  # legacy compatibility — some callbacks reference it

        # ------- Build UI
        self.content.add(self._build_layout())

        # Periodic flow recalc — same cadence as upstream (1 s)
        self.flow_timeout = GLib.timeout_add_seconds(1, self._update_flow)

    # =====================================================================
    # LAYOUT
    # =====================================================================
    def _build_layout(self):
        # Wrap everything in a Gtk.Stack so we can swap in a themed
        # cancel-confirm view on top of the main job-status content
        # without falling back to the default-styled KS Gtk.Dialog.
        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(150)

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4,
                        margin_start=self._scaled_w(6), margin_end=self._scaled_w(6),
                        margin_top=self._scaled_h(4), margin_bottom=self._scaled_h(4),
                        hexpand=True, vexpand=True)
        outer.pack_start(self._build_body(), True, True, 0)
        outer.pack_start(self._build_actions(), False, False, 0)
        self.stack.add_named(outer, "main")
        # cancel_confirm page is built lazily in cancel() so it can
        # reflect current exclude-object state.

        return self.stack

    def _build_body(self):
        body = Gtk.Box(spacing=8, hexpand=True, vexpand=True)
        # Vertical mode: stack thumb on top of facts. Landscape: side-by-side.
        if self._screen.vertical_mode:
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8,
                          hexpand=True, vexpand=True)
            col.pack_start(self._build_thumb_card(), False, False, 0)
            col.pack_start(self._build_facts(), True, True, 0)
            body.pack_start(col, True, True, 0)
        else:
            body.pack_start(self._build_thumb_card(), False, False, 0)
            body.pack_start(self._build_facts(), True, True, 0)
        return body

    def _build_thumb_card(self):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4,
                       hexpand=False, vexpand=True)
        self._apply_css(card, CSS_THUMB_CARD)

        self.thumb_image = Gtk.Image()
        # Reference design: 1024×600 → thumb 200 (landscape) / 160 (vertical).
        # 3DISM 2026-05-13: dropped base 220→200 and now use the v3 _scaled_w
        # helper (extra 0.92 compression on small screens) instead of the
        # bare ratio. This frees ~30 px on 800×480 LCDs so the facts column
        # to the right keeps the PRINTING badge + layer/height + Z mm suffix
        # inside the visible content area.
        thumb_base = 200 if not self._screen.vertical_mode else 160
        thumb_size = self._scaled_w(thumb_base)
        self.thumb_image.set_size_request(thumb_size, thumb_size)

        # Wrap in an event-box-like clickable button for fullscreen view
        btn = Gtk.Button()
        btn.add(self.thumb_image)
        btn.set_relief(Gtk.ReliefStyle.NONE)
        btn.connect("clicked", self.show_fullscreen_thumbnail)
        self._apply_css(btn,
            f"button {{ background: transparent; border: none; padding: 0; }}")
        card.pack_start(btn, True, True, 0)

        return card

    def _build_facts(self):
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6,
                      hexpand=True, vexpand=True)

        # Filename + state header
        head = Gtk.Box(spacing=8)
        self.lbl['file'] = Gtk.Label()
        _set_colored(self.lbl['file'], "--", WHITE, "qsize-large")
        self.lbl['file'].set_halign(Gtk.Align.START)
        self.lbl['file'].set_ellipsize(Pango.EllipsizeMode.END)
        self.lbl['file'].set_max_width_chars(28)
        self._strip_label_bg(self.lbl['file'])
        head.pack_start(self.lbl['file'], True, True, 0)

        self.lbl['state'] = Gtk.Label()
        _set_colored(self.lbl['state'], "PRINTING", GREEN, "qsize-medium")
        self.lbl['state'].set_halign(Gtk.Align.END)
        self._strip_label_bg(self.lbl['state'])
        head.pack_end(self.lbl['state'], False, False, 0)
        col.pack_start(head, False, False, 0)

        # Progress card with circular gauge
        col.pack_start(self._build_progress_card(), False, False, 0)

        # 3x2 grid of facts: Hotend, Bed, Z / Speed, Flow, Fan
        col.pack_start(self._build_fact_grid(), True, True, 0)

        # Time row — Elapsed left, Left right
        time_row = Gtk.Box(spacing=8, hexpand=True)
        elapsed = self._build_time_label('elapsed', 'ELAPSED', SUBTEXT)
        left    = self._build_time_label('left',    'LEFT',    GREEN)
        time_row.pack_start(elapsed, True, True, 0)
        time_row.pack_start(left,    True, True, 0)
        col.pack_start(time_row, False, False, 0)

        return col

    def _build_progress_card(self):
        card = Gtk.Box(spacing=8, hexpand=True)
        self._apply_css(card, CSS_CARD)

        # Drawing area for the progress arc
        self.progress_da = Gtk.DrawingArea()
        self.progress_da.set_size_request(self._scaled_w(72), self._scaled_h(72))
        self.progress_da.connect("draw", self._draw_progress)

        self.lbl['progress_text'] = Gtk.Label()
        _set_colored(self.lbl['progress_text'], "0%", GREEN, "qsize-progress")
        self.lbl['progress_text'].set_halign(Gtk.Align.START)
        self.lbl['progress_text'].set_valign(Gtk.Align.CENTER)
        self._strip_label_bg(self.lbl['progress_text'])

        # Layered: number on top of arc
        ov = Gtk.Overlay()
        ov.add(self.progress_da)
        # Use overlay only for the gauge itself; the big text sits to the right.

        # Wrap progress text in a vexpanding Box so the label itself
        # doesn't stretch (label-bg-fills-allocation issue).
        prog_align = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                             hexpand=True, vexpand=True)
        prog_align.set_valign(Gtk.Align.CENTER)
        prog_align.pack_start(self.lbl['progress_text'], False, False, 0)

        card.pack_start(ov, False, False, 0)
        card.pack_start(prog_align, True, True, 0)

        # Right side — layer / height stack
        layer_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2,
                            hexpand=False)
        self.lbl['layer'] = Gtk.Label()
        _set_colored(self.lbl['layer'], "layer --/--", SUBTEXT, "qsize-small")
        self.lbl['layer'].set_halign(Gtk.Align.END)
        self._strip_label_bg(self.lbl['layer'])
        self.lbl['height'] = Gtk.Label()
        _set_colored(self.lbl['height'], "height --", SUBTEXT, "qsize-small")
        self.lbl['height'].set_halign(Gtk.Align.END)
        self._strip_label_bg(self.lbl['height'])
        layer_box.pack_start(self.lbl['layer'],  False, False, 0)
        layer_box.pack_start(self.lbl['height'], False, False, 0)
        card.pack_end(layer_box, False, False, 0)

        return card

    def _build_fact_grid(self):
        grid = Gtk.Grid(row_homogeneous=True, column_homogeneous=True,
                        row_spacing=6, column_spacing=6,
                        hexpand=True, vexpand=True)

        cells = [
            # (key, title, color, initial_value)
            ('hotend', 'HOTEND', ORANGE, '-- / --'),
            ('bed',    'BED',    BLUE,   '-- / --'),
            ('z',      'Z',      WHITE,  '-- mm'),
            ('speed',  'SPEED',  GREEN,  '0 / 0 mm/s'),
            ('flow',   'FLOW',   GREEN,  '0 mm³/s'),
            ('fan',    'FAN',    SUBTEXT,'0%'),
        ]
        for idx, (k, t, c, init) in enumerate(cells):
            col = idx % 3
            row = idx // 3
            grid.attach(self._build_fact_card(k, t, c, init), col, row, 1, 1)
        return grid

    def _build_fact_card(self, key, title, color, initial):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2,
                       hexpand=True, vexpand=True)
        self._apply_css(card, CSS_CARD)

        # Title — small subtext label. set_text + class (no Pango colour).
        t = Gtk.Label()
        _set_colored(t, title, SUBTEXT, "qsize-xsmall")
        t.set_halign(Gtk.Align.START)
        self._strip_label_bg(t)
        card.pack_start(t, False, False, 0)

        align = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                        hexpand=True, vexpand=True)
        align.set_valign(Gtk.Align.CENTER)

        v = Gtk.Label()
        _set_colored(v, initial, color, "qsize-medium")
        v.set_halign(Gtk.Align.START)
        self._strip_label_bg(v)
        self.lbl[key] = v
        align.pack_start(v, False, False, 0)
        card.pack_start(align, True, True, 0)
        return card

    def _build_time_label(self, key, title, color):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2,
                       hexpand=True)
        self._apply_css(card, CSS_CARD)

        t = Gtk.Label()
        _set_colored(t, title, SUBTEXT, "qsize-xsmall")
        t.set_halign(Gtk.Align.START)
        self._strip_label_bg(t)
        card.pack_start(t, False, False, 0)

        v = Gtk.Label()
        _set_colored(v, "--", color, "qsize-medium")
        v.set_halign(Gtk.Align.START)
        self._strip_label_bg(v)
        self.lbl[key] = v
        card.pack_start(v, False, False, 0)
        return card

    # ---- Bottom action row -----------------------------------------------
    def _build_actions(self):
        # Each cell rebuilt by show_buttons_for_state() — keep a Gtk.Grid here.
        self.action_grid = Gtk.Grid(row_homogeneous=True,
                                    column_homogeneous=True,
                                    column_spacing=6,
                                    margin_top=self._scaled_h(4))
        self.action_grid.set_size_request(self._scaled_w(-1), self._scaled_h(70))

        # Build all action buttons up front; only some are attached at a time.
        self.btn['pause']   = self._mk_action_btn(_("Pause"),     CSS_BTN_PRIMARY,  self.pause)
        self.btn['resume']  = self._mk_action_btn(_("Resume"),    CSS_BTN_PRIMARY,  self.resume)
        self.btn['cancel']  = self._mk_action_btn(_("Cancel"),    CSS_BTN_DANGER,   self.cancel)
        self.btn['fine_tune']= self._mk_action_btn(_("Fine Tune"), CSS_BTN_NEUTRAL,
                                                   lambda w: self.menu_item_clicked(w, {"panel": "fine_tune"}))
        self.btn['settings']= self._mk_action_btn(_("Settings"),  CSS_BTN_NEUTRAL,
                                                  self._open_print_menu)
        self.btn['restart'] = self._mk_action_btn(_("Restart"),   CSS_BTN_PRIMARY,  self.restart)
        self.btn['menu']    = self._mk_action_btn(_("Main Menu"), CSS_BTN_NEUTRAL,  self.close_panel)
        self.btn['save_z_endstop'] = self._mk_action_btn(_("Save Z (Endstop)"),
                                                          CSS_BTN_PRIMARY,
                                                          lambda w: self.save_offset(w, "endstop"))
        self.btn['save_z_probe']   = self._mk_action_btn(_("Save Z (Probe)"),
                                                          CSS_BTN_PRIMARY,
                                                          lambda w: self.save_offset(w, "probe"))
        # Legacy aliases — old call-sites use self.buttons[...]
        self.buttons = self.btn
        self.buttons['button_grid'] = self.action_grid

        return self.action_grid

    def _mk_action_btn(self, label, css, on_click):
        btn = Gtk.Button()
        lbl = Gtk.Label()
        lbl.set_text(label)
        lbl.get_style_context().add_class("qsize-large")
        self._strip_label_bg(lbl)
        btn.add(lbl)
        btn.set_size_request(self._scaled_w(-1), self._scaled_h(64))
        btn.set_hexpand(True)
        btn.set_vexpand(False)
        btn.connect("clicked", on_click)
        self._apply_css(btn, css)
        return btn

    # =====================================================================
    # PROGRESS RING
    # =====================================================================
    def _draw_progress(self, da, ctx):
        w = da.get_allocated_width()
        h = da.get_allocated_height()
        cx, cy = w / 2, h / 2
        r = min(cx, cy) - 4

        # background ring
        ctx.set_source_rgb(0.20, 0.20, 0.20)
        ctx.set_line_width(8)
        ctx.arc(cx, cy, r, 0, 2 * pi)
        ctx.stroke()

        # progress arc
        if self.progress > 0:
            ctx.set_source_rgb(0.13, 0.77, 0.37)   # GREEN
            ctx.set_line_width(8)
            ctx.arc(cx, cy, r,
                    -pi / 2,
                    -pi / 2 + 2 * pi * max(0, min(1, self.progress)))
            ctx.stroke()

    # =====================================================================
    # PANEL LIFECYCLE
    # =====================================================================
    def activate(self):
        # No-op; inherit from base if needed.
        pass

    def deactivate(self):
        if self.flow_timeout is not None:
            GLib.source_remove(self.flow_timeout)
            self.flow_timeout = None
        if self.animation_timeout is not None:
            GLib.source_remove(self.animation_timeout)
            self.animation_timeout = None

    # =====================================================================
    # EVENT FROM PRINTER
    # =====================================================================
    def process_update(self, action, data):
        if action == "notify_gcode_response":
            if "action:cancel" in data:
                self.set_state("cancelled")
            elif "action:paused" in data:
                self.set_state("paused")
            elif "action:resumed" in data:
                self.set_state("printing")
            return
        elif action == "notify_metadata_update" and \
                isinstance(data, dict) and data.get('filename') == self.filename:
            self.get_file_metadata(response=True)
            return
        elif action != "notify_status_update":
            return

        # ---- Temperatures ----
        try:
            for x in self._printer.get_temp_devices():
                if x in data:
                    cur = self._printer.get_stat(x, "temperature") or 0
                    tgt = self._printer.get_stat(x, "target") or 0
                    if x.startswith("extruder"):
                        self.hotend_temp = f"{cur:.0f}"
                        self.hotend_target = f"{tgt:.0f}"
                        self._update_fact('hotend',
                            f'{self.hotend_temp} / {self.hotend_target} °C', ORANGE)
                    elif x == "heater_bed" or x.endswith("heater_bed"):
                        self.bed_temp = f"{cur:.0f}"
                        self.bed_target = f"{tgt:.0f}"
                        self._update_fact('bed',
                            f'{self.bed_temp} / {self.bed_target} °C', BLUE)
        except Exception:
            logging.exception("temp update failed")

        # ---- gcode_move (Z, speed, extrusion factor, z-offset) ----
        if 'gcode_move' in data:
            gm = data['gcode_move']
            if 'gcode_position' in gm:
                try:
                    self.pos_z = round(float(gm['gcode_position'][2]), 2)
                    if self.oheight > 0:
                        self._update_fact('z',
                            f'{self.pos_z:.2f} / {self.oheight:.1f} {self.mm}', WHITE)
                    else:
                        self._update_fact('z',
                            f'{self.pos_z:.2f} {self.mm}', WHITE)
                except Exception:
                    pass
            if 'extrude_factor' in gm:
                try:
                    self.extrusion = round(float(gm['extrude_factor']) * 100)
                except Exception:
                    pass
            if 'speed_factor' in gm:
                try:
                    self.speed = round(float(gm['speed_factor']) * 100)
                    self.speed_factor = float(gm['speed_factor'])
                except Exception:
                    pass
            if 'speed' in gm:
                try:
                    self.req_speed = round(float(gm['speed']) / 60 * self.speed_factor)
                    self._update_fact('speed',
                        f'{self.vel:.0f} / {self.req_speed:.0f} {self.mms}', GREEN)
                except Exception:
                    pass
            if 'homing_origin' in gm:
                try:
                    self.zoffset = float(gm['homing_origin'][2])
                except Exception:
                    pass

        # ---- motion_report (live velocity / extruder velocity) ----
        if 'motion_report' in data:
            mr = data['motion_report']
            if 'live_velocity' in mr:
                try:
                    self.vel = float(mr['live_velocity'])
                    self._update_fact('speed',
                        f'{self.vel:.0f} / {self.req_speed:.0f} {self.mms}', GREEN)
                except Exception:
                    pass
            if 'live_extruder_velocity' in mr:
                try:
                    self.flowstore.append(self.fila_section *
                                          float(mr['live_extruder_velocity']))
                except Exception:
                    pass
            if 'live_position' in mr:
                pos = mr['live_position']
                now = time()
                if self.prev_pos is not None and len(pos) >= 4:
                    interval = now - self.prev_pos[1]
                    if interval > 0:
                        try:
                            evelocity = (pos[3] - self.prev_pos[0][3]) / interval
                            self.flowstore.append(self.fila_section * evelocity)
                        except Exception:
                            pass
                self.prev_pos = [pos, now]

        # ---- fans ----
        try:
            for fan in self.fans:
                self.fans[fan]['speed'] = \
                    f"{self._printer.get_fan_speed(fan) * 100:.0f}%"
            if self.fans:
                first = next(iter(self.fans.values()))
                self._update_fact('fan', first['speed'], SUBTEXT)
        except Exception:
            pass

        # ---- print_stats ----
        if 'print_stats' in data:
            ps = data['print_stats']
            if 'state' in ps:
                self.set_state(ps['state'], msg=ps.get('message', ''))
            if 'filename' in ps:
                self.update_filename(ps['filename'])
            if 'info' in ps and isinstance(ps['info'], dict):
                cur_l = ps['info'].get('current_layer')
                tot_l = ps['info'].get('total_layer')
                if cur_l is not None or tot_l is not None:
                    cl = '--' if cur_l is None else str(cur_l)
                    tl = '--' if tot_l is None else str(tot_l)
                    _set_colored(self.lbl['layer'],
                                 f"layer {cl}/{tl}", WHITE,
                                 "qsize-small")
            if self.state in ("printing", "paused"):
                self.update_time_left()

    def _update_fact(self, key, text, color):
        if key not in self.lbl:
            return
        _set_colored(self.lbl[key], text, color, "qsize-medium")

    # =====================================================================
    # FLOW (1 s tick)
    # =====================================================================
    def _update_flow(self):
        if not self.flowstore:
            self.flowstore.append(0)
        try:
            self.flowrate = median(self.flowstore)
        except Exception:
            self.flowrate = 0.0
        self.flowstore = []
        self._update_fact('flow', f'{self.flowrate:.1f} {self.mms3}', GREEN)
        return True

    # =====================================================================
    # TIME LEFT (same algorithm as upstream, simplified)
    # =====================================================================
    def update_time_left(self):
        try:
            progress = self._calc_progress()
            print_duration = float(
                self._printer.get_stat('print_stats', 'print_duration')) or 0
            slicer_time = float(self.file_metadata.get('estimated_time') or 0)
            last_time = float(self.file_metadata.get('last_time') or 0)
            fila_used = float(self._printer.get_stat('print_stats',
                                                    'filament_used') or 0)
            fila_total = float(self.file_metadata.get('filament_total') or 0)
            if print_duration < 1:
                if last_time:
                    print_duration = last_time * progress
                elif slicer_time:
                    print_duration = slicer_time * progress

            filament_time = (print_duration / (fila_used / fila_total)) \
                if fila_total > 0 and fila_used > 0 else 0
            file_time = (print_duration / progress) if progress > 0 else 0

            timeleft_type = self._config.get_config()['main'] \
                .get('print_estimate_method', 'auto')
            if timeleft_type == "file":
                estimated = file_time
            elif timeleft_type == "filament":
                estimated = filament_time
            elif timeleft_type == "slicer":
                estimated = slicer_time
            else:
                estimated = self._estimate_time(
                    progress, print_duration, file_time,
                    filament_time, slicer_time, last_time)

            if estimated > 1:
                progress = min(max(print_duration / estimated, 0), 1)
                _set_colored(self.lbl['left'],
                             self.format_eta(estimated, print_duration),
                             GREEN, "qsize-medium")
            _set_colored(self.lbl['elapsed'],
                         self.format_time(print_duration),
                         WHITE, "qsize-medium")
            self.update_progress(progress)
        except Exception:
            logging.exception("update_time_left failed")

    def _calc_progress(self):
        try:
            if "gcode_start_byte" in self.file_metadata:
                fp = self._printer.get_stat('virtual_sdcard', 'file_position')
                gs = self.file_metadata['gcode_start_byte']
                ge = self.file_metadata['gcode_end_byte']
                if ge > gs:
                    return max(fp - gs, 0) / (ge - gs)
            return float(self._printer.get_stat('virtual_sdcard', 'progress')
                         or 0)
        except Exception:
            return 0.0

    def _estimate_time(self, progress, print_duration, file_time,
                       filament_time, slicer_time, last_time):
        estimate_above = 0.3
        try:
            slicer_time /= sqrt(self.speed_factor or 1)
        except Exception:
            pass
        if progress <= estimate_above:
            return last_time or slicer_time or filament_time or file_time
        weight_last = 4.0 if print_duration < last_time else 0
        weight_slicer = (1.0 + estimate_above - progress) \
            if print_duration < slicer_time else 0
        weight_filament = min(progress - estimate_above, 0.33) \
            if print_duration < filament_time else 0
        weight_file = progress - estimate_above
        total = weight_last + weight_slicer + weight_filament + weight_file
        if total == 0:
            return 0
        return (last_time * weight_last + slicer_time * weight_slicer +
                filament_time * weight_filament + file_time * weight_file) / total

    def update_progress(self, progress):
        self.progress = max(0, min(1, progress))
        if self.lbl.get('progress_text'):
            _set_colored(self.lbl['progress_text'],
                         f"{trunc(self.progress * 100)}%",
                         GREEN, "qsize-progress")
        if self.progress_da is not None:
            self.progress_da.queue_draw()

    # =====================================================================
    # STATE
    # =====================================================================
    def set_state(self, state, msg=""):
        new_state = state
        # Map upstream states to our display copy
        title_map = {
            "printing":   _("Printing"),
            "paused":     _("Paused"),
            "complete":   _("Complete"),
            "error":      _("Error"),
            "cancelling": _("Cancelling"),
            "cancelled":  _("Cancelled"),
            "standby":    _("Standby"),
        }
        badge_map = {
            "printing":   ("PRINTING",   GREEN),
            "paused":     ("PAUSED",     WARN),
            "complete":   ("COMPLETE",   GREEN),
            "error":      ("ERROR",      ERROR),
            "cancelling": ("CANCELLING", WARN),
            "cancelled":  ("CANCELLED",  ERROR),
            "standby":    ("STANDBY",    SUBTEXT),
        }

        if state in title_map:
            self._screen.set_panel_title(title_map[state])

        if state == "complete":
            self.update_progress(1)
            self._add_timeout(self._config.get_main_config()
                              .getint("job_complete_timeout", 0))
        elif state == "error":
            self._screen.show_popup_message(msg)
            self._add_timeout(self._config.get_main_config()
                              .getint("job_error_timeout", 0))
        elif state == "cancelled" or (state == "standby" and
                                      self.state == "cancelled"):
            self._add_timeout(self._config.get_main_config()
                              .getint("job_cancelled_timeout", 0))

        if state in badge_map:
            label, col = badge_map[state]
            _set_colored(self.lbl['state'], label, col, "qsize-medium")

        # Detect transition out of an active job. We capture this BEFORE
        # mutating self.state so we can compare reliably.
        was_active = self.state in ("printing", "paused")
        becomes_terminal = new_state in ("complete", "cancelled", "error")

        # Reset the once-per-job latch when a print starts.
        if new_state == "printing" and self.state != "printing":
            self._zoffset_prompt_shown = False

        if self.state != new_state:
            logging.debug(f"job_status state '{self.state}' -> '{new_state}'")
            self.state = new_state
            if self.thumb_dialog:
                self.close_dialog(self.thumb_dialog)
        self.show_buttons_for_state()

        # If the user adjusted the live z-offset during the print and the
        # print just ended, prompt to make it permanent. Skipped on
        # error-state because the offset that was active when things blew
        # up is rarely what the operator wants to commit.
        if was_active and becomes_terminal and new_state != "error":
            self._maybe_prompt_save_zoffset()

    # =====================================================================
    # Z-OFFSET POST-PRINT SAVE PROMPT
    # =====================================================================
    def _maybe_prompt_save_zoffset(self):
        """If the live z-offset is non-zero at print-end, ask the operator
        whether to commit it via Z_OFFSET_APPLY_PROBE / _ENDSTOP +
        SAVE_CONFIG. Idempotent: latches `_zoffset_prompt_shown` so we
        only ask once per finished job."""
        if self._zoffset_prompt_shown:
            return
        # Re-fetch from klippy in case process_update missed the last edge
        try:
            offset = self._printer.get_stat("gcode_move", "homing_origin")
            self.zoffset = float(offset[2]) if offset else 0.0
        except Exception:
            pass
        if abs(self.zoffset) < 0.0005:
            return  # nothing meaningful to save

        sign = "+" if self.zoffset > 0 else "-"
        magnitude = abs(self.zoffset)
        msg_lines = [
            _("Z offset was adjusted by %s%.3f mm during this print.")
                % (sign, magnitude),
            "",
            _("Save it permanently?"),
        ]
        label = Gtk.Label(hexpand=True, vexpand=True, wrap=True)
        label.set_markup("\n".join(msg_lines))
        label.set_justify(Gtk.Justification.CENTER)
        label.set_halign(Gtk.Align.CENTER)
        # Strip the KS-theme bg so the dialog reads clean.
        self._strip_label_bg(label)

        avail = self._printer.available_commands or []
        buttons = []
        if "Z_OFFSET_APPLY_PROBE" in avail:
            buttons.append({"name": _("Apply to Probe"),
                            "response": Gtk.ResponseType.OK,
                            "style": "dialog-default"})
        if "Z_OFFSET_APPLY_ENDSTOP" in avail:
            buttons.append({"name": _("Apply to Endstop"),
                            "response": Gtk.ResponseType.APPLY,
                            "style": "dialog-default"})
        buttons.append({"name": _("Skip"),
                        "response": Gtk.ResponseType.CANCEL,
                        "style": "dialog-error"})

        try:
            self._gtk.Dialog(_("Save Z Offset?"), buttons, label,
                             self._post_print_save_zoffset_confirm)
            self._zoffset_prompt_shown = True
        except Exception:
            logging.exception("post-print z-offset prompt failed")

    def _post_print_save_zoffset_confirm(self, dialog, response_id):
        try:
            self._gtk.remove_dialog(dialog)
        except Exception:
            pass
        if response_id == Gtk.ResponseType.OK:
            try:
                self._screen._ws.klippy.gcode_script("Z_OFFSET_APPLY_PROBE")
                self._screen._ws.klippy.gcode_script("SAVE_CONFIG")
            except Exception:
                logging.exception("Z_OFFSET_APPLY_PROBE failed")
        elif response_id == Gtk.ResponseType.APPLY:
            try:
                self._screen._ws.klippy.gcode_script("Z_OFFSET_APPLY_ENDSTOP")
                self._screen._ws.klippy.gcode_script("SAVE_CONFIG")
            except Exception:
                logging.exception("Z_OFFSET_APPLY_ENDSTOP failed")
        # CANCEL → user chose Skip; no-op.

    def _add_timeout(self, timeout):
        try:
            self._screen.screensaver.close()
        except Exception:
            pass
        if timeout != 0:
            GLib.timeout_add_seconds(timeout, self.close_panel)

    def show_buttons_for_state(self):
        if self.action_grid is None:
            return
        # Remove existing children
        for child in self.action_grid.get_children():
            self.action_grid.remove(child)

        if self.state == "printing":
            self._attach_actions(['pause', 'cancel', 'fine_tune', 'settings'])
            self.can_close = False
        elif self.state == "paused":
            self._attach_actions(['resume', 'cancel', 'fine_tune', 'settings'])
            self.can_close = False
        else:
            # Idle / cancelled / complete / error
            row = []
            try:
                offset = self._printer.get_stat("gcode_move", "homing_origin")
                self.zoffset = float(offset[2]) if offset else 0
            except Exception:
                self.zoffset = 0
            if self.zoffset != 0:
                if "Z_OFFSET_APPLY_ENDSTOP" in self._printer.available_commands:
                    row.append('save_z_endstop')
                if "Z_OFFSET_APPLY_PROBE" in self._printer.available_commands:
                    row.append('save_z_probe')
            if self.filename:
                row.append('restart')
            if self.state != "cancelling":
                row.append('menu')
                self.can_close = True
            # Pad to 4 cells if needed for visual balance
            while len(row) < 1:
                row.append('menu')
            self._attach_actions(row)

        try:
            self.content.show_all()
        except Exception:
            pass

    def _attach_actions(self, names):
        for col, name in enumerate(names):
            if name in self.btn:
                self.btn[name].set_sensitive(True)
                self.action_grid.attach(self.btn[name], col, 0, 1, 1)

    # =====================================================================
    # ACTIONS — same gcodes as upstream
    # =====================================================================
    def resume(self, widget):
        try:
            self._screen._ws.klippy.print_resume()
        except Exception:
            logging.exception("resume failed")

    def pause(self, widget):
        widget.set_sensitive(False)
        try:
            self._screen._ws.klippy.print_pause()
        except Exception:
            logging.exception("pause failed")

    def cancel(self, widget):
        """Open the themed cancel-confirm view. Replaces the default-styled
        KS Gtk.Dialog with our card-based layout — same behaviour, on-theme."""
        # Rebuild every time so exclude-object visibility reflects current
        # state of `printer.exclude_object.objects`.
        page = self._build_cancel_confirm_view()
        existing = self.stack.get_child_by_name("cancel_confirm")
        if existing is not None:
            self.stack.remove(existing)
        self.stack.add_named(page, "cancel_confirm")
        page.show_all()
        self.stack.set_visible_child_name("cancel_confirm")

    def _build_cancel_confirm_view(self):
        """Construct the themed confirm page. Vertical layout: warning
        banner on top, headline message, and a row of large action
        buttons at the bottom (Cancel Print / Exclude Object / Go Back)."""
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                        margin_start=self._scaled_w(20), margin_end=self._scaled_w(20),
                        margin_top=self._scaled_h(20), margin_bottom=self._scaled_h(20),
                        hexpand=True, vexpand=True)

        # Big warning glyph + title
        warn_lbl = Gtk.Label()
        warn_lbl.set_markup(
            f'<span size="64000" weight="bold" color="{ERROR}">{chr(9888)}</span>')
        warn_lbl.set_halign(Gtk.Align.CENTER)
        self._strip_label_bg(warn_lbl)
        outer.pack_start(warn_lbl, False, False, 0)

        title = Gtk.Label()
        title.set_markup(
            f'<span size="x-large" weight="bold" color="{WHITE}">'
            f'{_("Cancel this print?")}</span>')
        title.set_halign(Gtk.Align.CENTER)
        self._strip_label_bg(title)
        outer.pack_start(title, False, False, 0)

        # Subtitle / explanation
        sub = Gtk.Label()
        sub.set_markup(
            f'<span size="medium" color="{SUBTEXT}">'
            f'{_("The current print will stop and the toolhead will park.")}'
            f'</span>')
        sub.set_halign(Gtk.Align.CENTER)
        sub.set_justify(Gtk.Justification.CENTER)
        self._strip_label_bg(sub)
        outer.pack_start(sub, False, False, 0)

        # Spacer
        outer.pack_start(Gtk.Box(vexpand=True), True, True, 0)

        # Button row — fattened, big tap targets
        btn_row = Gtk.Box(spacing=10, hexpand=True, homogeneous=True)
        btn_row.set_size_request(self._scaled_w(-1), self._scaled_h(90))

        # Optional Exclude Object — only when more than one object on the bed
        try:
            objs = self._printer.get_stat("exclude_object", "objects") or []
            multi = len(objs) > 1
        except Exception:
            multi = False

        if multi:
            btn_row.pack_start(
                self._mk_confirm_btn(_("Exclude Object"), CSS_BTN_NEUTRAL,
                                     self._on_cancel_exclude_object), True, True, 0)

        btn_row.pack_start(
            self._mk_confirm_btn(_("Cancel Print"), CSS_BTN_DANGER,
                                 self._on_cancel_confirmed), True, True, 0)
        btn_row.pack_start(
            self._mk_confirm_btn(_("Go Back"), CSS_BTN_PRIMARY,
                                 self._on_cancel_back), True, True, 0)
        outer.pack_start(btn_row, False, False, 0)
        return outer

    def _mk_confirm_btn(self, label, css, on_click):
        """Helper: large themed action button used inside the cancel-confirm
        view. Same look as the bottom-bar action buttons but taller."""
        btn = Gtk.Button()
        lbl = Gtk.Label()
        lbl.set_text(label)
        lbl.get_style_context().add_class("qsize-large")
        self._strip_label_bg(lbl)
        btn.add(lbl)
        btn.set_size_request(self._scaled_w(-1), self._scaled_h(84))
        btn.set_hexpand(True)
        btn.connect("clicked", on_click)
        self._apply_css(btn, css)
        return btn

    def _on_cancel_back(self, widget):
        """User changed mind — return to the main job-status view."""
        self.stack.set_visible_child_name("main")

    def _on_cancel_exclude_object(self, widget):
        """User wants to exclude an object instead of cancelling. Return
        to main view, then navigate to the Exclude Object panel."""
        self.stack.set_visible_child_name("main")
        try:
            self.menu_item_clicked(None, {"panel": "exclude"})
        except Exception:
            logging.exception("nav to exclude panel failed")

    def _on_cancel_confirmed(self, widget):
        """User confirmed cancel — fire the cancel sequence."""
        # Return to main view first so the user sees state change feedback
        self.stack.set_visible_child_name("main")
        logging.debug("Cancelling print (themed-confirm)")
        self.set_state("cancelling")
        try:
            self._screen._ws.klippy.print_cancel()
        except Exception:
            logging.exception("cancel failed")

    def restart(self, widget):
        if self.filename:
            try:
                if self.state == "error":
                    self._screen._ws.klippy.gcode_script("SDCARD_RESET_FILE")
                self._screen._ws.klippy.print_start(self.filename)
                logging.info(f"Starting print: {self.filename}")
                self.new_print()
            except Exception:
                logging.exception("restart failed")

    def save_offset(self, widget, device):
        # Match upstream — open the same confirm dialog.
        sign = "+" if self.zoffset > 0 else "-"
        label = Gtk.Label(hexpand=True, vexpand=True, wrap=True)
        if device == "probe":
            msg = _("Apply %s%.3f offset to Probe?") % (sign, abs(self.zoffset))
        elif device == "endstop":
            msg = _("Apply %s%.3f offset to Endstop?") % (sign, abs(self.zoffset))
        else:
            msg = "Apply offset?"
        label.set_label(msg)
        buttons = [
            {"name": _("Apply"), "response": Gtk.ResponseType.APPLY,
             "style": 'dialog-default'},
            {"name": _("Cancel"), "response": Gtk.ResponseType.CANCEL,
             "style": 'dialog-error'},
        ]
        self._gtk.Dialog(_("Save Z"), buttons, label,
                         self.save_confirm, device)

    def save_confirm(self, dialog, response_id, device):
        self._gtk.remove_dialog(dialog)
        if response_id != Gtk.ResponseType.APPLY:
            return
        try:
            if device == "probe":
                self._screen._ws.klippy.gcode_script("Z_OFFSET_APPLY_PROBE")
            elif device == "endstop":
                self._screen._ws.klippy.gcode_script("Z_OFFSET_APPLY_ENDSTOP")
            self._screen._ws.klippy.gcode_script("SAVE_CONFIG")
        except Exception:
            logging.exception("save offset failed")

    def close_panel(self, widget=None):
        if self.can_close:
            try:
                self._screen.state_ready(wait=False)
            except Exception:
                logging.exception("close_panel failed")

    def _open_print_menu(self, widget):
        """Open the themed More menu (qalam_more) — same grid the user
        sees from the Home screen — instead of KS's default print menu
        or a print-specific variant. The More grid's items are all
        already themed (Temperature, Bed Level, Bed Mesh, Input Shaper,
        Fans, Remote Access, Info, Resume Print) so we get full design
        consistency for free."""
        try:
            self._screen.show_panel("qalam_more", _("More"))
        except Exception:
            logging.exception("open qalam_more failed; falling back to "
                              "default _go_to_submenu")
            try:
                self._screen._go_to_submenu(widget, "")
            except Exception:
                logging.exception("default submenu also failed")

    def new_print(self):
        try:
            self._screen.screensaver.close()
        except Exception:
            pass
        if "virtual_sdcard" in self._printer.data:
            self._printer.data["virtual_sdcard"]["progress"] = 0
        self.update_progress(0.0)
        self.set_state("printing")

    # =====================================================================
    # FILENAME / THUMBNAIL / METADATA
    # =====================================================================
    def update_filename(self, filename):
        if not filename or filename == self.filename:
            return
        self.filename = filename
        base = os.path.splitext(filename)[0]
        _set_colored(self.lbl['file'], base, WHITE, "qsize-large")
        self.filename_label = {"complete": base, "current": base}
        self.get_file_metadata()

    def get_file_metadata(self, response=False):
        try:
            if self._files.file_metadata_exists(self.filename):
                self._update_file_metadata()
            elif not response:
                logging.debug("Cannot find file metadata. Listening...")
                self._files.request_metadata(self.filename)
            self.show_file_thumbnail()
        except Exception:
            logging.exception("get_file_metadata failed")

    def _update_file_metadata(self):
        try:
            self.file_metadata = self._files.get_file_info(self.filename)
            if "object_height" in self.file_metadata:
                self.oheight = float(self.file_metadata['object_height'])
                _set_colored(self.lbl['height'],
                             f"height {self.oheight:.1f} {self.mm}",
                             SUBTEXT, "qsize-small")
        except Exception:
            logging.exception("_update_file_metadata failed")

    def show_file_thumbnail(self):
        try:
            if self._screen.vertical_mode:
                max_w = self._screen.width * 0.45
                max_h = self._screen.height * 0.30
            else:
                max_w = max_h = 220
            pixbuf = self.get_file_image(self.filename, max_w, max_h)
            if pixbuf is None or self.thumb_image is None:
                return
            self.thumb_image.set_from_pixbuf(pixbuf)
        except Exception:
            logging.exception("show_file_thumbnail failed")

    def show_fullscreen_thumbnail(self, widget):
        try:
            pixbuf = self.get_file_image(self.filename,
                                         self._screen.width * 0.9,
                                         self._screen.height * 0.75)
            if pixbuf is None:
                return
            image = Gtk.Image.new_from_pixbuf(pixbuf)
            image.set_vexpand(True)
            self.thumb_dialog = self._gtk.Dialog(
                self.filename, None, image, self.close_dialog)
        except Exception:
            logging.exception("fullscreen thumb failed")

    def close_dialog(self, dialog=None, response_id=None):
        try:
            self._gtk.remove_dialog(dialog)
        except Exception:
            pass
        self.thumb_dialog = None

    # =====================================================================
    # CSS HELPER
    # =====================================================================
    @staticmethod
    def _apply_css(widget, css_str):
        try:
            p = Gtk.CssProvider()
            p.load_from_data(css_str.encode())
            widget.get_style_context().add_provider(
                p, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        except Exception:
            pass

    @staticmethod
    def _strip_label_bg(label):
        """Make the label widget render without a background. We use both
        a per-widget USER-priority CSS provider AND the deprecated
        Gtk.Widget.override_background_color path, because:
          * CSS alone can't always defeat Pango-text-rendering bg fill
            on this GTK 3.24 / Pango build.
          * override_background_color bypasses CSS entirely and is the
            most reliable way to force transparent backgrounds in
            GTK 3, despite the deprecation notice."""
        try:
            p = Gtk.CssProvider()
            p.load_from_data(
                b"label {"
                b"  background-color: transparent;"
                b"  background-image: none;"
                b"  box-shadow: none;"
                b"  text-shadow: none;"
                b"}"
            )
            label.get_style_context().add_provider(
                p, Gtk.STYLE_PROVIDER_PRIORITY_USER)
        except Exception:
            pass
        try:
            transparent = Gdk.RGBA(0, 0, 0, 0)
            label.override_background_color(Gtk.StateFlags.NORMAL,
                                             transparent)
            # Also nuke any inherited bg in selected/active/focus states.
            for flag in (Gtk.StateFlags.SELECTED,
                         Gtk.StateFlags.ACTIVE,
                         Gtk.StateFlags.FOCUSED,
                         Gtk.StateFlags.PRELIGHT):
                label.override_background_color(flag, transparent)
        except Exception:
            pass
