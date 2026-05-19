"""
3DISM QALAM - Fans Panel
Bambu-lab inspired, green-on-black, clean cards. Restructured 2026-05-10
to mirror qalam_bed_mesh's uniform card pattern: every controllable fan
gets a card with the same vertical hierarchy (title → subtitle → status
→ big readout → ± buttons → footer), so cards in the row read as a
consistent grid instead of a mixed bag of layouts.

The user-controllable knobs are:
  - Part cooling fan speed (0-100%)
  - Chamber target temperature (with ±, step 5°C)

Other fans (auto-managed by firmware: heater_fan, controller_fan, the
internal CB1/MCU temperature_fan, fan_generic, etc.) are surfaced in a
read-only status row at the bottom — operator can see they're alive but
doesn't accidentally fight the firmware.

Copyright (C) 2026  3DISM
"""

import logging

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk, GLib, Pango
from ks_includes.screen_panel import ScreenPanel


# ----- KlipperScreen theme override --------------------------------------
# Strip the white background that the base KS theme paints on labels with
# mixed-colour markup. Tag a widget with `qalam-clear-bg` to opt in.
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


# ----- Design language ---------------------------------------------------
# Same tokens used across qalam_*.py panels — keep in sync with
# qalam_bed_mesh / qalam_filament for consistent visual identity.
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

# Card style — neutral border (default state)
CSS_CARD = (
    f"box {{"
    f"  background: {CARD_BG};"
    f"  border: 1px solid {CARD_BORDER};"
    f"  border-radius: 14px;"
    f"  padding: 8px 12px;"
    f"}}"
)

# Card style — green border (when fan is currently active / non-zero)
# Mirrors qalam_bed_mesh's CSS_RANGE_CARD_SAVED pattern: at-a-glance
# visual cue that this card is "doing something" right now.
CSS_CARD_ACTIVE = (
    f"box {{"
    f"  background: {CARD_BG};"
    f"  border: 2px solid {GREEN};"
    f"  border-radius: 14px;"
    f"  padding: 7px 11px;"
    f"}}"
)

# ± button (used in chamber/part cards for temp/speed adjust)
CSS_PM_BUTTON = (
    f"button {{"
    f"  background: {CARD_BG_HI};"
    f"  border: 1px solid {CARD_BORDER};"
    f"  border-radius: 10px;"
    f"  padding: 6px;"
    f"}}"
    f" button:active {{ background: #3a3a3a; }}"
)

# Preset pill (Off / 25 / 50 / 75 / 100 for part-cooling)
CSS_PILL = (
    f"button {{"
    f"  background: {CARD_BG};"
    f"  border: 1px solid {CARD_BORDER};"
    f"  border-radius: 8px;"
    f"  padding: 2px 4px;"        # tightened — was 4px 8px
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
    f"  padding: 2px 4px;"        # tightened — was 4px 8px
    f"  min-width: 0px;"
    f"}}"
    f" button:active {{ background: {GREEN_DARK}; }}"
)

# Status row card (auto-managed firmware fans)
CSS_STATUS_CARD = (
    f"box {{"
    f"  background: {CARD_BG};"
    f"  border: 1px solid {CARD_BORDER};"
    f"  border-radius: 10px;"
    f"  padding: 6px 10px;"
    f"}}"
)


# Part-fan speed presets (0-100%)
PART_PRESETS = [0, 25, 50, 75, 100]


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
        title = title or _("Fans")
        super().__init__(screen, title)
        _install_theme_overrides_once()

        # Discover what the printer has
        self.has_part_fan = self._has_part_fan()
        self.chamber_keys = self._discover_temperature_fans()
        self.status_fans  = self._discover_status_fans()

        self.update_timer = None
        self.part_pct = self._part_speed_pct()
        self.part_btns = {}
        self.part_readout = None
        self.part_status_lbl = None
        self.part_card = None
        self.chamber_readouts = {}
        self.chamber_status_lbls = {}
        self.chamber_cards = {}
        self.status_lbls = {}

        # Adjust step for chamber temp (degrees per ±)
        self.chamber_delta = 5

        # ---- root layout ------------------------------------------
        # Mirror qalam_bed_mesh: vertical box with workflow hint at top,
        # cards row in the middle (vexpand), status row at the bottom.
        main = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8,
                       margin_start=self._scaled_w(6), margin_end=self._scaled_w(6),
                       margin_top=self._scaled_h(4), margin_bottom=self._scaled_h(4),
                       hexpand=True, vexpand=True)
        main.pack_start(self._build_workflow_hint(), False, False, 0)
        main.pack_start(self._build_main_row(),      True,  True,  0)
        main.pack_end(  self._build_status_row(),    False, False, 0)
        self.content.add(main)

    # =========================================================
    # DISCOVERY (unchanged from previous version)
    # =========================================================
    def _has_part_fan(self):
        try:
            return "fan" in (self._printer.get_fans() or [])
        except Exception:
            return False

    def _discover_temperature_fans(self):
        """Return user-meaningful temperature_fan section keys
        (e.g. chamber). Internal protective fans (CB1 / MCU cooling)
        are split off into the status row — operator shouldn't fiddle
        with their targets.
        """
        out = []
        try:
            for sec in (self._printer.get_temp_fans() or []):
                # sec is e.g. "temperature_fan chamber_fan"
                name = sec.split(" ", 1)[1] if " " in sec else sec
                if name.lower() in ("raspberry_pi", "cb1", "mcu",
                                    "host", "pi"):
                    continue
                out.append(sec)
        except Exception as e:
            logging.debug("get_temp_fans failed: %s", e)
        logging.info("qalam_fans: temperature_fans (controllable): %s", out)
        return out

    def _discover_status_fans(self):
        """All fans that are auto-managed by firmware — listed in the
        status row so the operator can see they're alive without being
        able to interfere. Includes [heater_fan ...], [controller_fan
        ...], [fan_generic ...], and the "internal" temperature_fans we
        excluded from the controllable cards above.
        """
        out = []
        try:
            for sec in (self._printer.get_fans() or []):
                if sec == "fan":
                    continue   # part-cooling already shown as a card
                if sec.startswith("heater_fan "):
                    out.append(("heater_fan", sec))
                elif sec.startswith("controller_fan "):
                    out.append(("controller_fan", sec))
                elif sec.startswith("fan_generic "):
                    out.append(("fan_generic", sec))
        except Exception as e:
            logging.debug("get_fans failed: %s", e)

        try:
            for sec in (self._printer.get_temp_fans() or []):
                name = sec.split(" ", 1)[1] if " " in sec else sec
                if name.lower() in ("raspberry_pi", "cb1", "mcu",
                                    "host", "pi"):
                    out.append(("status_temp_fan", sec))
        except Exception:
            pass
        logging.info("qalam_fans: status fans: %s", out)
        return out

    def _part_speed_pct(self):
        try:
            speed = self._printer.get_stat("fan", "speed") or 0.0
            return int(round(float(speed) * 100))
        except Exception:
            return 0

    # =========================================================
    # WORKFLOW HINT (top — single-line on small screens)
    # =========================================================
    def _build_workflow_hint(self):
        # 3DISM 2026-05-13: dropped from medium/wrapped (2-line, ~44 px) to
        # small/ellipsized (1-line, ~18 px) so the bottom status row (Hotend
        # Fan / Raspberry Pi) stays on-screen on 800×480 LCDs.
        lbl = Gtk.Label()
        lbl.set_markup(
            f'<span size="small" color="{SUBTEXT}">'
            f'Part-cooling + chamber fan controls'
            f'</span>')
        lbl.set_halign(Gtk.Align.CENTER)
        lbl.set_ellipsize(Pango.EllipsizeMode.END)
        return lbl

    # =========================================================
    # MAIN ROW — Part-cooling card + Chamber card(s)
    # =========================================================
    def _build_main_row(self):
        # homogeneous=True + pack_start(fill=True) so each card fills its
        # equal-width cell (chamber was rendering at natural width 289 px
        # while part got 508 — fill=False was letting them desync).
        # valign=START keeps cards top-aligned; empty space falls below.
        row = Gtk.Box(spacing=10, homogeneous=True,
                      hexpand=True, vexpand=True,
                      valign=Gtk.Align.START)
        if self.has_part_fan:
            row.pack_start(self._build_part_card(),    True, True, 0)
        for key in self.chamber_keys:
            row.pack_start(self._build_chamber_card(key), True, True, 0)
        if not self.has_part_fan and not self.chamber_keys:
            placeholder = Gtk.Label()
            placeholder.set_markup(
                f'<span size="medium" color="{SUBTEXT}">'
                f'No user-controllable fans configured.</span>')
            row.pack_start(placeholder, True, True, 0)
        return row

    # =========================================================
    # CARD BUILDERS — uniform 6-section vertical hierarchy
    # =========================================================
    # Both Part Cooling and Chamber cards share this shape so cards
    # in the row read as a consistent grid. Mirrors qalam_bed_mesh.
    #
    #   ┌──────────────────┐
    #   │   PART COOLING   │  ← title (xx-large bold)
    #   │   Layer cooling  │  ← subtitle (medium SUBTEXT)
    #   │   ● running      │  ← status (medium with colored dot)
    #   │       50%        │  ← big readout (xx-large bold)
    #   │   [−10]  [+10]   │  ← ± buttons (60 px tall)
    #   │ [Off][25][50]... │  ← footer (presets / step indicator)
    #   └──────────────────┘

    def _build_part_card(self):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6,
                       hexpand=True, vexpand=False)
        self._apply_css(card, CSS_CARD)
        self.part_card = card

        # 1. Title
        title = Gtk.Label()
        title.set_markup(
            f'<span size="large" weight="bold" color="{WHITE}">'
            f'PART COOLING</span>')
        title.set_halign(Gtk.Align.CENTER)
        card.pack_start(title, False, False, 0)

        # 2. Subtitle
        sub = Gtk.Label()
        sub.set_markup(
            f'<span size="medium" color="{SUBTEXT}">'
            f'Layer cooling</span>')
        sub.set_halign(Gtk.Align.CENTER)
        card.pack_start(sub, False, False, 0)

        # 3. Status (running / off, with colored dot)
        self.part_status_lbl = Gtk.Label()
        self.part_status_lbl.set_halign(Gtk.Align.CENTER)
        self.part_status_lbl.get_style_context().add_class("qalam-clear-bg")
        card.pack_start(self.part_status_lbl, False, False, 0)
        self._refresh_part_status()

        # 4. Big readout (50%)
        self.part_readout = Gtk.Label()
        self.part_readout.set_halign(Gtk.Align.CENTER)
        self.part_readout.set_margin_top(2)
        self.part_readout.get_style_context().add_class("qalam-clear-bg")
        card.pack_start(self.part_readout, False, False, 0)
        self._update_part_readout()

        # 5. ± buttons (±10%)
        pm_row = Gtk.Box(spacing=8, homogeneous=True, margin_top=self._scaled_h(4))
        minus = self._make_pm_button("−10%", ERROR,
                                     lambda *_: self._on_part_step(None, -10))
        plus  = self._make_pm_button("+10%", GREEN,
                                     lambda *_: self._on_part_step(None, +10))
        pm_row.pack_start(minus, True, True, 0)
        pm_row.pack_start(plus,  True, True, 0)
        card.pack_start(pm_row, False, False, 0)

        # 6. Preset row (Off / 25 / 50 / 75 / 100) — narrow labels
        # without the % sign so 5 buttons fit comfortably across the
        # card width without forcing the panel to overflow horizontally.
        preset_row = Gtk.Box(spacing=3, homogeneous=True, margin_top=self._scaled_h(4))
        for pct in PART_PRESETS:
            btn = Gtk.Button()
            lbl = Gtk.Label()
            label_text = "Off" if pct == 0 else f"{pct}"
            lbl.set_markup(
                f'<span size="small" weight="bold">{label_text}</span>')
            btn.add(lbl)
            btn.set_size_request(self._scaled_w(-1), self._scaled_h(34))
            btn.connect("clicked", self._on_part_preset, pct)
            preset_row.pack_start(btn, True, True, 0)
            self.part_btns[pct] = btn
        card.pack_start(preset_row, False, False, 0)
        self._refresh_part_selection()

        return card

    def _build_chamber_card(self, sec_key):
        # sec_key looks like "temperature_fan chamber_fan"
        name = sec_key.split(" ", 1)[1].replace("_", " ").title()

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6,
                       hexpand=True, vexpand=False)
        self._apply_css(card, CSS_CARD)
        self.chamber_cards[sec_key] = card

        # 1. Title
        title = Gtk.Label()
        title.set_markup(
            f'<span size="large" weight="bold" color="{WHITE}">'
            f'{name.upper()}</span>')
        title.set_halign(Gtk.Align.CENTER)
        card.pack_start(title, False, False, 0)

        # 2. Subtitle
        sub = Gtk.Label()
        sub.set_markup(
            f'<span size="medium" color="{SUBTEXT}">'
            f'Enclosure heat</span>')
        sub.set_halign(Gtk.Align.CENTER)
        card.pack_start(sub, False, False, 0)

        # 3. Status (target / off with colored dot)
        status_lbl = Gtk.Label()
        status_lbl.set_halign(Gtk.Align.CENTER)
        status_lbl.get_style_context().add_class("qalam-clear-bg")
        card.pack_start(status_lbl, False, False, 0)
        self.chamber_status_lbls[sec_key] = status_lbl

        # 4. Big temperature readout (32° / 40°)
        readout = Gtk.Label()
        readout.set_halign(Gtk.Align.CENTER)
        readout.set_margin_top(2)
        readout.get_style_context().add_class("qalam-clear-bg")
        card.pack_start(readout, False, False, 0)
        self.chamber_readouts[sec_key] = readout

        # 5. ± buttons (±5°C target)
        pm_row = Gtk.Box(spacing=8, homogeneous=True, margin_top=self._scaled_h(4))
        minus = self._make_pm_button("−", ERROR,
                                     lambda *_: self._on_chamber_adjust(
                                         None, sec_key, -1))
        plus  = self._make_pm_button("+", GREEN,
                                     lambda *_: self._on_chamber_adjust(
                                         None, sec_key, +1))
        pm_row.pack_start(minus, True, True, 0)
        pm_row.pack_start(plus,  True, True, 0)
        card.pack_start(pm_row, False, False, 0)

        # 6. Step indicator footer (mirrors part card's preset row height)
        step_lbl = Gtk.Label()
        step_lbl.set_markup(
            f'<span size="medium" color="{SUBTEXT}">'
            f'Step: {self.chamber_delta} °C</span>')
        step_lbl.set_halign(Gtk.Align.CENTER)
        step_lbl.set_margin_top(4)
        # Same physical height as part card's preset row so the two cards
        # align bottom-to-bottom when packed side-by-side.
        step_lbl.set_size_request(self._scaled_w(-1), self._scaled_h(38))
        card.pack_start(step_lbl, False, False, 0)

        return card

    def _make_pm_button(self, text, color, handler):
        """Build a uniform ± button. Used by both part and chamber cards
        so spacing/sizing stays consistent."""
        btn = Gtk.Button()
        lbl = Gtk.Label()
        lbl.set_markup(
            f'<span size="x-large" weight="bold" color="{color}">'
            f'{text}</span>')
        btn.add(lbl)
        btn.set_size_request(self._scaled_w(-1), self._scaled_h(52))
        btn.connect("clicked", handler)
        self._apply_css(btn, CSS_PM_BUTTON)
        return btn

    # =========================================================
    # PART CARD — refreshes
    # =========================================================
    def _refresh_part_status(self):
        if not self.part_status_lbl:
            return
        running = self.part_pct > 0
        if running:
            self.part_status_lbl.set_markup(
                f'<span color="{GREEN}">●</span>  '
                f'<span size="medium" color="{WHITE}">running</span>')
        else:
            self.part_status_lbl.set_markup(
                f'<span color="{DIM}">●</span>  '
                f'<span size="medium" color="{SUBTEXT}">off</span>')

    def _refresh_part_selection(self):
        for pct, btn in self.part_btns.items():
            self._apply_css(btn,
                CSS_PILL_SELECTED if pct == self.part_pct else CSS_PILL)

    def _update_part_readout(self):
        if not self.part_readout:
            return
        col = GREEN if self.part_pct > 0 else WHITE
        self.part_readout.set_markup(
            f'<span size="xx-large" weight="bold" color="{col}">'
            f'{self.part_pct}%</span>')
        # Re-style card border based on running/off
        if self.part_card is not None:
            self._apply_css(self.part_card,
                CSS_CARD_ACTIVE if self.part_pct > 0 else CSS_CARD)

    def _on_part_preset(self, w, pct):
        self.part_pct = max(0, min(100, int(pct)))
        self._send_part_speed(self.part_pct)
        self._refresh_part_selection()
        self._refresh_part_status()
        self._update_part_readout()

    def _on_part_step(self, w, delta):
        self.part_pct = max(0, min(100, int(self.part_pct) + int(delta)))
        self._send_part_speed(self.part_pct)
        self._refresh_part_selection()
        self._refresh_part_status()
        self._update_part_readout()

    def _send_part_speed(self, pct):
        s = max(0, min(255, int(round(pct * 255 / 100))))
        try:
            if s == 0:
                self._screen._ws.klippy.gcode_script("M107")
            else:
                self._screen._ws.klippy.gcode_script(f"M106 S{s}")
        except Exception as e:
            logging.exception("M106/M107 failed: %s", e)

    # =========================================================
    # CHAMBER CARD — refreshes + adjust
    # =========================================================
    def _refresh_chamber_card(self, sec_key, cur, tgt):
        """Update one chamber card's status, readout, and border."""
        active = bool(tgt and tgt > 0)

        # Status line
        slbl = self.chamber_status_lbls.get(sec_key)
        if slbl is not None:
            if active:
                slbl.set_markup(
                    f'<span color="{GREEN}">●</span>  '
                    f'<span size="medium" color="{WHITE}">'
                    f'target {tgt:.0f}°</span>')
            else:
                slbl.set_markup(
                    f'<span color="{DIM}">●</span>  '
                    f'<span size="medium" color="{SUBTEXT}">off</span>')

        # Big readout
        rlbl = self.chamber_readouts.get(sec_key)
        if rlbl is not None and cur is not None:
            if active:
                cur_color = GREEN if abs(cur - tgt) <= 2 else WARN
                rlbl.set_markup(
                    f'<span size="xx-large" weight="bold" color="{cur_color}">'
                    f'{cur:.0f}°</span>'
                    f'<span size="large" color="{SUBTEXT}"> / </span>'
                    f'<span size="x-large" weight="bold" color="{GREEN}">'
                    f'{tgt:.0f}°</span>')
            else:
                rlbl.set_markup(
                    f'<span size="xx-large" weight="bold" color="{WHITE}">'
                    f'{cur:.0f}°</span>'
                    f'<span size="large" color="{SUBTEXT}"> / </span>'
                    f'<span size="large" color="{DIM}">off</span>')

        # Active-state card border
        card = self.chamber_cards.get(sec_key)
        if card is not None:
            self._apply_css(card,
                CSS_CARD_ACTIVE if active else CSS_CARD)

    def _on_chamber_adjust(self, w, sec_key, sign):
        try:
            tgt = float(self._printer.get_stat(sec_key, "target") or 0)
        except Exception:
            tgt = 0.0
        new_tgt = max(0, tgt + sign * self.chamber_delta)
        try:
            cfg = self._printer.get_config_section(sec_key) or {}
            max_tmp = int(float(cfg.get("max_temp", 70)))
            if new_tgt > max_tmp:
                new_tgt = max_tmp
                self._screen.show_popup_message(
                    _("Capped at max_temp: %d°") % max_tmp)
        except Exception:
            pass
        try:
            name = sec_key.split(" ", 1)[1]
            self._screen._ws.klippy.set_temp_fan_temp(name, int(new_tgt))
            self._printer.set_stat(sec_key, {"target": int(new_tgt)})
        except Exception as e:
            logging.exception("set_temp_fan_temp failed: %s", e)

    # =========================================================
    # STATUS ROW — auto/firmware-managed fans (kept lean)
    # =========================================================
    def _build_status_row(self):
        wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4,
                       margin_top=self._scaled_h(2))
        title = Gtk.Label()
        title.set_markup(
            f'<span size="small" color="{SUBTEXT}">'
            f'Status — auto-managed by firmware</span>')
        title.set_halign(Gtk.Align.START)
        title.set_margin_start(4)
        wrap.pack_start(title, False, False, 0)

        if not self.status_fans:
            return wrap

        row = Gtk.Box(spacing=6, homogeneous=True)
        for kind, sec in self.status_fans:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2,
                           hexpand=True)
            self._apply_css(card, CSS_STATUS_CARD)

            name = sec.split(" ", 1)[1].replace("_", " ").title()
            n = Gtk.Label()
            n.set_markup(
                f'<span size="small" color="{SUBTEXT}">{name}</span>')
            n.set_halign(Gtk.Align.START)
            card.pack_start(n, False, False, 0)

            v = Gtk.Label()
            v.set_markup(
                f'<span size="medium" weight="bold" color="{WHITE}">--</span>')
            v.set_halign(Gtk.Align.START)
            v.get_style_context().add_class("qalam-clear-bg")
            card.pack_start(v, False, False, 0)
            self.status_lbls[sec] = (kind, v)
            row.pack_start(card, True, True, 0)
        wrap.pack_start(row, False, False, 0)
        return wrap

    # =========================================================
    # LIVE UPDATES (unchanged communication, refreshes now drive
    # the new uniform-card refresh helpers)
    # =========================================================
    def activate(self):
        if self.update_timer is None:
            self.update_timer = GLib.timeout_add_seconds(1, self._tick)
        self._refresh()

    def deactivate(self):
        if self.update_timer is not None:
            GLib.source_remove(self.update_timer)
            self.update_timer = None

    def _tick(self):
        self._refresh()
        return True

    def _refresh(self):
        # Part-cooling readout (only sync from external M106 changes —
        # never overwrite while user is mid-tap)
        try:
            speed = float(self._printer.get_stat("fan", "speed") or 0)
            ext_pct = int(round(speed * 100))
            if ext_pct != self.part_pct:
                self.part_pct = ext_pct
                self._refresh_part_selection()
                self._refresh_part_status()
                self._update_part_readout()
        except Exception:
            pass

        # Chamber temp-fan refresh (uniform helper handles status, readout,
        # active-border in one place)
        for sec_key in self.chamber_readouts:
            try:
                cur = self._printer.get_stat(sec_key, "temperature")
                tgt = self._printer.get_stat(sec_key, "target")
            except Exception:
                continue
            self._refresh_chamber_card(sec_key, cur, tgt)

        # Status row — auto-managed fans
        for sec, (kind, lbl) in self.status_lbls.items():
            try:
                if kind == "status_temp_fan":
                    cur = self._printer.get_stat(sec, "temperature")
                    s   = self._printer.get_stat(sec, "speed")
                    txt = (f"{cur:.0f}°  "
                           f"{int(round((s or 0) * 100))}%")
                else:
                    s = self._printer.get_stat(sec, "speed")
                    txt = (f"{int(round((s or 0) * 100))}%"
                           if s is not None else "—")
                lbl.set_markup(
                    f'<span size="medium" weight="bold" color="{WHITE}">'
                    f'{txt}</span>')
            except Exception:
                pass

    def process_update(self, action, data):
        if action != "notify_status_update":
            return
        keys = ("fan",) + tuple(self.chamber_readouts.keys()) + \
               tuple(s for s, _ in self.status_lbls.items())
        if any(k in data for k in keys):
            self._refresh()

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
