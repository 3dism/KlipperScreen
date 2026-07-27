"""
3DISM QALAM - Bed Mesh Panel (temp-range workflow)
Bambu-lab inspired, green-on-black, clean cards.

Workflow:
  - Three temp ranges: 60-80, 80-100, 100-120 °C.
  - Each saves to a profile name matching its range (e.g. '60-80').
  - START_PRINT forwards bed_temp to _LOAD_BED_MESH which auto-picks
    the matching range profile.
  - Operator calibrates each range from this panel: pick target temp,
    tap Calibrate, tap Start in the themed confirm view, watch
    progress, panel auto-returns when SAVE_CONFIG restarts klippy.

Layout:
  Main view: 3 range cards (60-80, 80-100, 100-120)
  Operation view (stack): "confirm" then "running" modes
Copyright (C) 2026  3DISM
"""

import json as _json
import logging
import time as _time
import urllib.request as _urlreq

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk, GLib, Pango
from ks_includes.screen_panel import ScreenPanel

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

CSS_RANGE_CARD = (
    f"box {{"
    f"  background: {CARD_BG};"
    f"  border: 1px solid {CARD_BORDER};"
    f"  border-radius: 14px;"
    f"  padding: 8px 12px;"
    f"}}"
)

CSS_RANGE_CARD_SAVED = (
    f"box {{"
    f"  background: {CARD_BG};"
    f"  border: 2px solid {GREEN};"
    f"  border-radius: 14px;"
    f"  padding: 7px 11px;"
    f"}}"
)

CSS_PM_BUTTON = (
    f"button {{"
    f"  background: {CARD_BG_HI};"
    f"  border: 1px solid {CARD_BORDER};"
    f"  border-radius: 10px;"
    f"  padding: 6px;"
    f"}}"
    f" button:active {{ background: #3a3a3a; }}"
)

CSS_BTN_PRIMARY = (
    f"button {{"
    f"  background: {CARD_BG};"
    f"  border: 2px solid {GREEN};"
    f"  border-radius: 12px;"
    f"  padding: 8px;"
    f"}}"
    f" button:active {{ background: {CARD_BG_HI}; }}"
)

CSS_BTN_NEUTRAL = (
    f"button {{"
    f"  background: {CARD_BG};"
    f"  border: 1px solid {CARD_BORDER};"
    f"  border-radius: 12px;"
    f"  padding: 8px;"
    f"}}"
    f" button:active {{ background: {CARD_BG_HI}; }}"
)


TEMP_RANGES = [
    # (lo, hi, default_target, profile_name, description)
    (60,  80,  70,  "60-80",   "PLA / TPU"),
    (80,  100, 90,  "80-100",  "PETG / ASA"),
    (100, 120, 110, "100-120", "ABS / PC"),
]


def _query_state(macro_name):
    try:
        with _urlreq.urlopen(
            f"http://127.0.0.1:7125/printer/objects/query?gcode_macro%20{macro_name}",
            timeout=1.0,
        ) as resp:
            data = _json.load(resp)
        return data["result"]["status"].get(
            f"gcode_macro {macro_name}", {}) or {}
    except Exception as e:
        logging.debug("query %s failed: %s", macro_name, e)
        return {}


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
        title = title or _("Bed Mesh")
        super().__init__(screen, title)

        self.update_timer = None

        # Per-range UI state
        self.range_targets = {pname: default
                              for _, _, default, pname, _ in TEMP_RANGES}
        self.range_widgets = {}      # pname -> dict
        self.op_active = False
        self.op_done = False
        # Pending calibration tuple while in "confirm" mode
        self.op_pending = None       # (pname, target_temp)
        self.op_mode = None          # None / "confirm" / "running"

        # Stack: main + operation
        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(180)
        self.stack.set_hexpand(True)
        self.stack.set_vexpand(True)
        self.stack.add_named(self._build_main_view(),      "main")
        self.stack.add_named(self._build_operation_view(), "operation")
        self.stack.set_visible_child_name("main")

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                        hexpand=True, vexpand=True)
        outer.pack_start(self.stack, True, True, 0)
        self.content.add(outer)

    # ===========================================================
    # MAIN VIEW
    # ===========================================================
    def _build_main_view(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6,
                      margin_start=self._scaled_w(6), margin_end=self._scaled_w(6),
                      margin_top=self._scaled_h(2), margin_bottom=self._scaled_h(2),
                      hexpand=True, vexpand=True)

        # Header — workflow hint (1-line; small font + no-wrap reclaims
        # ~30 px of vertical bleed on 800×480 LCDs).
        title = Gtk.Label()
        title.set_markup(
            f'<span size="small" color="{SUBTEXT}">'
            f'Profile auto-selected from bed temp at print start'
            f'</span>')
        title.set_halign(Gtk.Align.CENTER)
        title.set_ellipsize(Pango.EllipsizeMode.END)
        box.pack_start(title, False, False, 0)

        row = Gtk.Box(spacing=8, homogeneous=True,
                      hexpand=True, vexpand=True,
                      valign=Gtk.Align.START)
        for lo, hi, default_tgt, pname, desc in TEMP_RANGES:
            row.pack_start(self._build_range_card(lo, hi, pname, desc),
                           True, False, 0)
        box.pack_start(row, True, True, 0)

        return box

    def _build_range_card(self, lo, hi, pname, desc):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3,
                       hexpand=True, vexpand=False)
        self._apply_css(card, CSS_RANGE_CARD)

        # Range header — bigger
        rng = Gtk.Label()
        rng.set_markup(
            f'<span size="xx-large" weight="bold" color="{WHITE}">'
            f'{lo}-{hi}°C</span>')
        rng.set_halign(Gtk.Align.CENTER)
        card.pack_start(rng, False, False, 0)

        sub = Gtk.Label()
        sub.set_markup(
            f'<span size="medium" color="{SUBTEXT}">{desc}</span>')
        sub.set_halign(Gtk.Align.CENTER)
        card.pack_start(sub, False, False, 0)

        # Saved indicator
        status_lbl = Gtk.Label()
        status_lbl.set_markup(
            f'<span size="medium" color="{DIM}">checking…</span>')
        status_lbl.set_halign(Gtk.Align.CENTER)
        card.pack_start(status_lbl, False, False, 0)

        # Target temp display
        target_lbl = Gtk.Label()
        target_lbl.set_halign(Gtk.Align.CENTER)
        target_lbl.set_margin_top(self._scaled_h(3))
        card.pack_start(target_lbl, False, False, 0)
        self._refresh_target_label(pname, target_lbl)

        # ± buttons
        pm_row = Gtk.Box(spacing=6, homogeneous=True, margin_top=self._scaled_h(2))
        minus = Gtk.Button()
        ml = Gtk.Label()
        ml.set_markup(
            f'<span size="xx-large" weight="bold" color="{ERROR}">−</span>')
        minus.add(ml)
        minus.set_size_request(self._scaled_w(-1), self._scaled_h(56))
        minus.connect("clicked", self._on_target_step, pname, -1, lo, hi)
        self._apply_css(minus, CSS_PM_BUTTON)
        pm_row.pack_start(minus, True, True, 0)

        plus = Gtk.Button()
        pl = Gtk.Label()
        pl.set_markup(
            f'<span size="xx-large" weight="bold" color="{GREEN}">+</span>')
        plus.add(pl)
        plus.set_size_request(self._scaled_w(-1), self._scaled_h(56))
        plus.connect("clicked", self._on_target_step, pname, +1, lo, hi)
        self._apply_css(plus, CSS_PM_BUTTON)
        pm_row.pack_start(plus, True, True, 0)
        card.pack_start(pm_row, False, False, 0)

        # Calibrate button
        cal = Gtk.Button()
        cl = Gtk.Label()
        cl.set_markup(
            f'<span size="large" weight="bold" color="{GREEN}">'
            f'Calibrate</span>')
        cal.add(cl)
        cal.set_size_request(self._scaled_w(-1), self._scaled_h(58))
        cal.connect("clicked", self._on_calibrate_request, pname, lo, hi)
        self._apply_css(cal, CSS_BTN_PRIMARY)
        cal.set_margin_top(self._scaled_h(3))
        card.pack_start(cal, False, False, 0)

        self.range_widgets[pname] = {
            'card':       card,
            'status_lbl': status_lbl,
            'target_lbl': target_lbl,
        }
        return card

    def _refresh_target_label(self, pname, target_lbl=None):
        target_lbl = target_lbl or \
                     self.range_widgets.get(pname, {}).get('target_lbl')
        if target_lbl is None:
            return
        t = self.range_targets[pname]
        target_lbl.set_markup(
            f'<span size="medium" color="{SUBTEXT}">target </span>'
            f'<span size="xx-large" weight="bold" color="{WHITE}">{t}°</span>')

    def _on_target_step(self, w, pname, sign, lo, hi):
        cur = self.range_targets[pname]
        new = max(lo, min(hi - 1, cur + sign))
        self.range_targets[pname] = new
        self._refresh_target_label(pname)

    def _on_calibrate_request(self, w, pname, lo, hi):
        if self.op_active:
            self._screen.show_popup_message(
                _("Calibration already running."))
            return
        target = self.range_targets[pname]
        self.op_pending = (pname, target)
        self._enter_operation_view(mode="confirm")

    # ===========================================================
    # OPERATION VIEW (confirm mode + running mode in one stack page)
    # ===========================================================
    def _build_operation_view(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10,
                      margin_start=self._scaled_w(24), margin_end=self._scaled_w(24),
                      margin_top=self._scaled_h(18), margin_bottom=self._scaled_h(18),
                      hexpand=True, vexpand=True)

        # Title (CONFIRM banner or CALIBRATING / COMPLETE)
        self.op_title = Gtk.Label()
        self.op_title.set_markup(
            f'<span size="xx-large" weight="bold" color="{GREEN}">--</span>')
        self.op_title.set_halign(Gtk.Align.CENTER)
        box.pack_start(self.op_title, False, False, 0)

        # Subtitle (the temp/profile combo we're operating on)
        self.op_subtitle = Gtk.Label()
        self.op_subtitle.set_markup(
            f'<span size="large" color="{SUBTEXT}">--</span>')
        self.op_subtitle.set_halign(Gtk.Align.CENTER)
        box.pack_start(self.op_subtitle, False, False, 0)

        # Big bed-temp readout (only relevant during running)
        self.op_temp_card = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            halign=Gtk.Align.CENTER)
        self._apply_css(self.op_temp_card,
            f"box {{ background: {CARD_BG};"
            f" border: 2px solid {CARD_BORDER};"
            f" border-radius: 16px; padding: 12px 28px; }}")
        self.op_temp = Gtk.Label()
        self.op_temp.set_markup(
            f'<span size="36000" weight="bold" color="{WHITE}">--°/--°</span>')
        self.op_temp.set_halign(Gtk.Align.CENTER)
        self.op_temp_card.pack_start(self.op_temp, False, False, 0)
        box.pack_start(self.op_temp_card, False, False, 0)

        # Progress bar (running mode)
        self.op_progress = Gtk.ProgressBar()
        self.op_progress.set_show_text(True)
        self.op_progress.set_text("Preparing…")
        self.op_progress.set_margin_start(20)
        self.op_progress.set_margin_end(20)
        box.pack_start(self.op_progress, False, False, 6)

        # Phase / explanation card (used in both modes)
        phase_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                             halign=Gtk.Align.FILL,
                             margin_top=self._scaled_h(4))
        self._apply_css(phase_card,
            f"box {{ background: {CARD_BG};"
            f" border: 1px solid {CARD_BORDER};"
            f" border-radius: 12px; padding: 14px 18px; }}")
        self.op_phase = Gtk.Label()
        self.op_phase.set_markup(
            f'<span size="medium" color="{WHITE}">--</span>')
        self.op_phase.set_halign(Gtk.Align.CENTER)
        self.op_phase.set_line_wrap(True)
        self.op_phase.set_justify(Gtk.Justification.CENTER)
        phase_card.pack_start(self.op_phase, False, False, 0)
        box.pack_start(phase_card, False, False, 0)

        # Action buttons (visible in confirm mode, hidden in running)
        self.op_action_row = Gtk.Box(spacing=8, homogeneous=True,
                                     margin_top=self._scaled_h(8))
        self.op_btn_start = Gtk.Button()
        sl = Gtk.Label()
        sl.set_markup(
            f'<span size="x-large" weight="bold" color="{GREEN}">'
            f'▶  Start</span>')
        self.op_btn_start.add(sl)
        self.op_btn_start.set_size_request(self._scaled_w(-1), self._scaled_h(76))
        self.op_btn_start.connect("clicked", self._on_confirm_start)
        self._apply_css(self.op_btn_start, CSS_BTN_PRIMARY)
        self.op_action_row.pack_start(self.op_btn_start, True, True, 0)

        self.op_btn_cancel = Gtk.Button()
        cl = Gtk.Label()
        cl.set_markup(
            f'<span size="x-large" weight="bold" color="{WHITE}">'
            f'Cancel</span>')
        self.op_btn_cancel.add(cl)
        self.op_btn_cancel.set_size_request(self._scaled_w(-1), self._scaled_h(76))
        self.op_btn_cancel.connect("clicked", self._on_confirm_cancel)
        self._apply_css(self.op_btn_cancel, CSS_BTN_NEUTRAL)
        self.op_action_row.pack_start(self.op_btn_cancel, True, True, 0)

        box.pack_start(self.op_action_row, False, False, 0)

        # Spacer to push action row to bottom in confirm mode
        box.pack_start(Gtk.Label(hexpand=True, vexpand=True),
                       True, True, 0)

        return box

    def _enter_operation_view(self, mode):
        self.op_mode = mode
        self.op_active = True
        self.op_done = False
        self._refresh_op_view()
        self.stack.set_visible_child_name("operation")

    def _exit_operation_view(self):
        self.op_active = False
        self.op_done = False
        self.op_mode = None
        self.op_pending = None
        self.stack.set_visible_child_name("main")
        return False

    def _refresh_op_view(self):
        if self.op_mode == "confirm" and self.op_pending:
            pname, target = self.op_pending
            self.op_title.set_markup(
                f'<span size="xx-large" weight="bold" color="{GREEN}">'
                f'CALIBRATE BED MESH</span>')
            self.op_subtitle.set_markup(
                f'<span size="large" color="{SUBTEXT}">'
                f'@ </span>'
                f'<span size="x-large" weight="bold" color="{WHITE}">'
                f'{target}°C</span>'
                f'<span size="large" color="{SUBTEXT}"> → save as profile </span>'
                f'<span size="x-large" weight="bold" color="{GREEN}">'
                f'\'{pname}\'</span>')
            self.op_phase.set_markup(
                f'<span size="medium" color="{WHITE}">'
                f'The bed will heat to {target}°C, the toolhead will home, '
                f'then probe the full grid. This takes about 5 minutes. '
                f'When complete, the printer will reload its config.'
                f'</span>')
            self.op_temp_card.hide()
            self.op_progress.hide()
            self.op_action_row.show_all()
        elif self.op_mode == "running":
            title = ("COMPLETE" if self.op_done else "CALIBRATING BED MESH")
            self.op_title.set_markup(
                f'<span size="xx-large" weight="bold" color="{GREEN}">'
                f'{title}</span>')
            self.op_temp_card.show_all()
            self.op_progress.show()
            self.op_action_row.hide()

    def _on_confirm_start(self, w):
        if not self.op_pending:
            return
        pname, target = self.op_pending
        try:
            self._screen._ws.klippy.gcode_script(
                f"BED_MESH_CALIBRATE_FOR_TEMP BED_TEMP={target}")
        except Exception as e:
            logging.exception("BED_MESH_CALIBRATE_FOR_TEMP failed: %s", e)
            self._screen.show_popup_message(
                _("Failed to start calibration: %s") % e)
            self._exit_operation_view()
            return
        self.op_mode = "running"
        self.op_started_at = _time.time()
        self._refresh_op_view()

    def _on_confirm_cancel(self, w):
        self._exit_operation_view()

    # ===========================================================
    # LIVE UPDATES
    # ===========================================================
    def activate(self):
        # 3DISM: sync to the printer's real state before the first tick so
        # re-entering can never show a stale operation screen.
        try:
            self._poll_op_state()
        except Exception as e:
            logging.debug("qalam_bed_mesh: activate sync failed: %s", e)
        if self.update_timer is None:
            self.update_timer = GLib.timeout_add_seconds(1, self._tick)
        self._refresh_status_indicators()

    def deactivate(self):
        if self.update_timer is not None:
            GLib.source_remove(self.update_timer)
            self.update_timer = None

    def _tick(self):
        # Always poll macro state (catches calibrations started elsewhere
        # too, e.g. from Mainsail).
        self._poll_op_state()
        if not self.op_active:
            self._refresh_status_indicators()
        return True

    def _refresh_status_indicators(self):
        try:
            saved = list(self._printer.get_stat("bed_mesh", "profiles") or {})
        except Exception:
            saved = []
        for lo, hi, default_tgt, pname, desc in TEMP_RANGES:
            w = self.range_widgets.get(pname)
            if not w:
                continue
            is_saved = pname in saved
            if is_saved:
                self._apply_css(w['card'], CSS_RANGE_CARD_SAVED)
                w['status_lbl'].set_markup(
                    f'<span size="medium" weight="bold" color="{GREEN}">'
                    f'●  saved</span>')
            else:
                self._apply_css(w['card'], CSS_RANGE_CARD)
                w['status_lbl'].set_markup(
                    f'<span size="medium" color="{SUBTEXT}">'
                    f'○  not saved yet</span>')

    def _poll_op_state(self):
        st = _query_state("QALAM_BED_MESH_STATE")
        if not st:
            return
        try:
            active    = int(st.get("active", 0))
            phase     = str(st.get("phase", "") or "")
            tgt       = float(st.get("target_temp", 0) or 0)
            pname     = str(st.get("profile_name", "") or "")
            completed = int(st.get("completed", 0))
        except (TypeError, ValueError):
            return

        # Sync with actual state — if a calibration started outside our
        # confirm flow (e.g. Mainsail), enter running mode directly.
        if active and self.op_mode != "running":
            self.op_pending = (pname or "?", int(tgt) if tgt else 0)
            self.op_mode = "running"
            self.op_started_at = _time.time()
            self.op_active = True
            self._refresh_op_view()
            self.stack.set_visible_child_name("operation")

        # 3DISM 2026-07-26: mirror the printer. Previously the view only
        # exited on `completed`, so a mesh that ABORTED (error / state reset,
        # active->0 with completed==0) stranded the operation screen forever
        # -- same class of bug the filament panel had.
        if (not active) and (not completed) and self.op_mode == "running":
            if _time.time() - getattr(self, "op_started_at", 0.0) >= 3.0:
                logging.info("qalam_bed_mesh: macro no longer active -- "
                             "returning to main view")
                self._exit_operation_view()
            return

        if self.op_mode != "running":
            return

        # ---- live bed temp readout ----
        try:
            bed_cur = float(self._printer.get_stat(
                "heater_bed", "temperature"))
            bed_tgt = float(self._printer.get_stat(
                "heater_bed", "target") or 0)
        except Exception:
            bed_cur = bed_tgt = 0.0
        col = (GREEN if bed_tgt > 0 and abs(bed_cur - bed_tgt) <= 1
               else WARN if bed_tgt > 0 else WHITE)
        tgt_disp = int(bed_tgt) if bed_tgt > 0 else int(tgt)
        self.op_temp.set_markup(
            f'<span size="36000" weight="bold" color="{col}">'
            f'{bed_cur:.0f}°</span>'
            f'<span size="x-large" color="{SUBTEXT}"> / </span>'
            f'<span size="x-large" weight="bold" color="{GREEN}">'
            f'{tgt_disp}°</span>')

        # ---- subtitle ----
        if pname:
            self.op_subtitle.set_markup(
                f'<span size="large" color="{SUBTEXT}">'
                f'saving as profile </span>'
                f'<span size="x-large" weight="bold" color="{WHITE}">'
                f'{pname}</span>')

        # ---- phase + progress ----
        if completed:
            self.op_done = True
            self.op_title.set_markup(
                f'<span size="xx-large" weight="bold" color="{GREEN}">'
                f'COMPLETE</span>')
            self.op_progress.set_fraction(1.0)
            self.op_progress.set_text("Done")
            self.op_phase.set_markup(
                f'<span size="medium" weight="bold" color="{WHITE}">'
                f'mesh saved as {pname} — printer is reloading config'
                f'</span>')
            # klippy is restarting via SAVE_CONFIG; auto-return after
            # brief hold so user sees the COMPLETE confirmation.
            GLib.timeout_add_seconds(4, self._exit_operation_view)
        else:
            display = phase or "running…"
            self.op_phase.set_markup(
                f'<span size="medium" weight="bold" color="{WHITE}">'
                f'{GLib.markup_escape_text(display)}</span>')
            phase_lower = phase.lower()
            if "heating" in phase_lower and bed_tgt > 0:
                frac = max(0.0, min(1.0, bed_cur / bed_tgt))
                self.op_progress.set_fraction(frac)
                self.op_progress.set_text(
                    f"heating  {bed_cur:.0f}° / {int(bed_tgt)}°  "
                    f"({int(frac*100)}%)")
            elif "homing" in phase_lower:
                self.op_progress.set_fraction(0.4)
                self.op_progress.set_text("homing")
            elif "level" in phase_lower or "tilt" in phase_lower:
                self.op_progress.set_fraction(0.5)
                self.op_progress.set_text("levelling")
            elif "measur" in phase_lower or "mesh" in phase_lower:
                self.op_progress.set_fraction(0.7)
                self.op_progress.set_text("measuring grid")
            elif "saving" in phase_lower:
                self.op_progress.set_fraction(0.95)
                self.op_progress.set_text("saving")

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
