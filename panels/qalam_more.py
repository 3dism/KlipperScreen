"""
3DISM QALAM - More Menu Panel
Bambu-lab inspired, green-on-black, clean cards. Matches qalam_home.py /
qalam_filament.py / qalam_move.py / qalam_print.py.

Replaces the default 'menu' panel that the home screen's "More" button
opened. That default uses generic KlipperScreen styling; this version
re-themes the same 8 navigation targets as a 4x2 card grid.

Items (in order):
  Temperature, Bed Level, Bed Mesh, Input Shaper,
  Remote Access, System, Settings, Resume Print (PLR with confirm)
Copyright (C) 2026  3DISM
"""

import logging

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib, Pango
from ks_includes.screen_panel import ScreenPanel

# ----- Design language (same as qalam_filament.py / qalam_move.py) ----------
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

# Resume Print is a meaningful action (recovers from power loss) — give
# it green emphasis so it's visually distinct from the navigation cards.
CSS_CARD_PRIMARY = (
    f"button {{"
    f"  background: {CARD_BG};"
    f"  border: 2px solid {GREEN};"
    f"  border-radius: 12px;"
    f"  padding: 3px;"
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


    def __init__(self, screen, title, items=None):
        # KlipperScreen passes items=[...] when invoked via show_panel("menu",
        # ..., items=...). We accept it so the signature is compatible with
        # the menu dispatch path, but we ignore the contents — our items
        # are baked in below for guaranteed visual consistency.
        title = title or _("More")
        super().__init__(screen, title)

        # Item table:
        # (icon_name, label, target_panel_or_None,
        #  gcode_or_None, confirm_message_or_None, primary_style)
        #
        # Updated 2026-05-05:
        #  - Settings removed (the user reported they ~never use it)
        #  - Fans added in its place (part cooling + chamber fan control)
        #  - System renamed Info, points at qalam_info (serial+model badge)
        #  - Resume Print now opens the qalam_resume_print panel so the
        #    operator can review the recoverable-print state before
        #    committing, rather than getting a one-shot confirm dialog.
        #
        # Updated 2026-05-07:
        #  - Print-mode variant: when opened during an active print or
        #    paused state, swap Bed Level + Bed Mesh out for Filament
        #    (load/unload). Bed leveling/meshing aren't safe to invoke
        #    while printing, but mid-print filament swaps (M600-style)
        #    are a real use case so the entry should be one tap away.
        is_printing_now = self._is_printing_state()
        if is_printing_now:
            # Print-mode: 8 items (fills the 4×2 grid).
            # `Move` was added 2026-05-10 — the user pauses mid-print to
            # nudge an axis and needs jogging without leaving the printing
            # context (Bed Level / Bed Mesh stay hidden — those are unsafe
            # while a print is underway).
            self.items = [
                ("heat-up",  _("Temperature"),    "qalam_temperature",   None, None, False),
                ("spool",    _("Filament"),       "qalam_filament",      None, None, False),
                ("move",     _("Move"),           "qalam_move",          None, None, False),
                ("move",     _("Input Shaper"),   "qalam_input_shaper",  None, None, False),
                ("fan",      _("Fans"),           "qalam_fans",          None, None, False),
                ("network",  _("Remote Access"),  "qalam_remote_access", None, None, False),
                ("info",     _("Info"),           "qalam_info",          None, None, False),
                ("resume",   _("Resume Print"),   "qalam_resume_print",  None, None, True),
            ]
        else:
            # Idle / home-mode: original 8-item layout.
            self.items = [
                ("heat-up",   _("Temperature"),    "qalam_temperature",   None, None, False),
                ("bed-level", _("Bed Level"),      "qalam_bed_level",     None, None, False),
                ("bed-mesh",  _("Bed Mesh"),       "qalam_bed_mesh",      None, None, False),
                ("move",      _("Input Shaper"),   "qalam_input_shaper",  None, None, False),
                ("fan",       _("Fans"),           "qalam_fans",          None, None, False),
                ("network",   _("Remote Access"),  "qalam_remote_access", None, None, False),
                ("info",      _("Info"),           "qalam_info",          None, None, False),
                ("resume",    _("Resume Print"),   "qalam_resume_print",  None, None, True),
            ]

        # Layout — same vbox-with-vexpand-grid shape used by the other panels
        main = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4,
                       margin_start=self._scaled_w(6), margin_end=self._scaled_w(6),
                       margin_top=self._scaled_h(4), margin_bottom=self._scaled_h(2),
                       hexpand=True, vexpand=True)
        main.pack_start(self._build_grid(), True, True, 0)
        self.content.add(main)

    # =========================================================
    # GRID — 4 cols x 2 rows in landscape, 2 cols x 4 rows in portrait
    # =========================================================
    def _build_grid(self):
        cols = 2 if self._screen.vertical_mode else 4
        grid = Gtk.Grid(row_homogeneous=True, column_homogeneous=True,
                        row_spacing=8, column_spacing=8,
                        hexpand=True, vexpand=True)

        for idx, (icon, label, panel, gcode, confirm, is_primary) in \
                enumerate(self.items):
            col = idx % cols
            row = idx // cols
            btn = self._gtk.Button(icon, label)
            btn.set_hexpand(True)
            btn.set_vexpand(True)
            self._apply_css(btn,
                CSS_CARD_PRIMARY if is_primary else CSS_CARD)
            btn.connect("clicked", self._on_item_clicked,
                        panel, gcode, confirm, label)
            grid.attach(btn, col, row, 1, 1)

        return grid

    # =========================================================
    # CLICK HANDLER — navigate or confirm-then-send-gcode
    # =========================================================
    def _on_item_clicked(self, w, panel_name, gcode_script,
                         confirm_msg, label):
        if panel_name:
            # Pure navigation
            try:
                self._screen.show_panel(panel_name, label)
            except Exception as e:
                logging.exception("show_panel(%s) failed: %s",
                                  panel_name, e)
                self._screen.show_popup_message(
                    _("Failed to open %s") % label)
            return

        if gcode_script:
            if confirm_msg:
                # KlipperScreen's standard confirm-then-send pattern
                self._screen._confirm_send_action(
                    None,
                    confirm_msg,
                    "printer.gcode.script",
                    {"script": gcode_script},
                )
            else:
                try:
                    self._screen._ws.klippy.gcode_script(gcode_script)
                except Exception as e:
                    logging.exception("gcode send failed: %s", e)

    # =========================================================
    # PRINT-STATE DETECTION
    # =========================================================
    def _is_printing_state(self):
        """True if the printer is currently running a job or paused.
        Source of truth: ks_includes/printer.py's `state` field which
        mirrors moonraker's `printer.state`. Includes 'paused' because
        a paused operator typically still wants the print-mode menu
        (they're triaging a filament-out / clog scenario, not idle)."""
        try:
            return getattr(self._printer, "state", None) in (
                "printing", "paused")
        except Exception:
            return False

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
