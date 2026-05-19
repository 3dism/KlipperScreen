"""
3DISM QALAM - Temperature Panel
Bambu-lab inspired, green-on-black, clean cards. Matches qalam_filament.py
/ qalam_move.py / qalam_print.py / qalam_more.py.

Layout:
  ┌─────────────────┬─────────────────┐
  │   HOTEND        │   BED           │   ← side-by-side big cards,
  │   247°/240°     │   100°/100°     │     each self-contained
  │                 │                 │
  │  [  −  ][  +  ] │  [  −  ][  +  ] │   ← ± inline
  └─────────────────┴─────────────────┘
        (chamber as a 3rd column if present)

  Step (°C):  [ 1 ][ 5 ][ 10 ][ 25 ]      ← shared step picker

  [Cooldown][  PLA  ][  PETG  ][  ABS  ]  ← preset row
Copyright (C) 2026  3DISM
"""

import logging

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

CSS_HEATER_CARD = (
    f"box {{"
    f"  background: {CARD_BG};"
    f"  border: 1px solid {CARD_BORDER};"
    f"  border-radius: 14px;"
    f"  padding: 12px 16px;"
    f"}}"
)

# Symmetric — both -/+ buttons use the same neutral outline so they
# read as equally-weighted touch targets. Direction is conveyed by the
# icon's colour (red minus / green plus), NOT by the border weight.
CSS_PM_BUTTON = (
    f"button {{"
    f"  background: {CARD_BG_HI};"
    f"  border: 1px solid {CARD_BORDER};"
    f"  border-radius: 10px;"
    f"  padding: 4px;"
    f"}}"
    f" button:active {{ background: #3a3a3a; }}"
)

CSS_CARD_DANGER = (
    f"button {{"
    f"  background: {CARD_BG};"
    f"  border: 2px solid {ERROR};"
    f"  border-radius: 10px;"
    f"  padding: 4px;"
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

DEFAULT_DELTAS = ["1", "5", "10", "25"]
DEFAULT_DELTA  = "10"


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
        title = title or _("Temperature")
        super().__init__(screen, title)

        self.heaters     = self._discover_heaters()
        self.delta       = DEFAULT_DELTA
        try:
            self.preheats = list(self._screen._config.get_preheat_options())
        except Exception:
            self.preheats = []

        self.heater_cards     = {}      # key -> dict with widgets
        self.delta_btns       = {}
        self.update_timer     = None

        # ---- root layout ------------------------------------------
        main = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6,
                       margin_start=self._scaled_w(6), margin_end=self._scaled_w(6),
                       margin_top=self._scaled_h(4), margin_bottom=self._scaled_h(4),
                       hexpand=True, vexpand=True)
        main.pack_start(self._build_heater_row(), True,  True,  0)
        main.pack_start(self._build_delta_row(),  False, False, 0)
        main.pack_start(self._build_preset_row(), False, False, 0)
        self.content.add(main)

    # =========================================================
    # HEATER DISCOVERY
    # =========================================================
    def _discover_heaters(self):
        """Build an ordered list of {key, name, icon, device, type} for
        every controllable heater. Strategy:
          1. `get_tools()` → hotends (extruder, extruder1, ...)
          2. `get_heaters()` for everything else (heater_bed + generic)

        We intentionally don't rely on `has_heated_bed()` — different
        KlipperScreen versions expose different attribute sets, and a
        missing/exception result silently dropped the bed card on .95.
        """
        heaters = []
        tool_keys = set()

        # Hotends
        try:
            for tool in (self._printer.get_tools() or []):
                tool_keys.add(tool)
                num = self._printer.get_tool_number(tool)
                label = "Hotend" if num == 0 else f"Hotend {num}"
                heaters.append({'key': tool, 'name': label,
                                'icon': 'extruder', 'device': tool,
                                'type': 'tool'})
        except Exception as e:
            logging.debug("get_tools failed: %s", e)

        # Heated bed first (so it sits to the right of the hotend),
        # then any generic chambers.
        try:
            heater_list = list(self._printer.get_heaters() or [])
        except Exception as e:
            logging.debug("get_heaters failed: %s", e)
            heater_list = []

        if 'heater_bed' in heater_list:
            heaters.append({'key': 'heater_bed', 'name': 'Bed',
                            'icon': 'bed', 'device': 'heater_bed',
                            'type': 'bed'})

        for h in heater_list:
            if h in tool_keys or h == 'heater_bed':
                continue
            name = h.split(' ', 1)[1] if ' ' in h else h
            heaters.append({'key': h, 'name': name.title(),
                            'icon': 'heat-up', 'device': h,
                            'type': 'generic'})

        logging.info("qalam_temperature: discovered heaters: %s",
                     [h['key'] for h in heaters])
        return heaters

    # =========================================================
    # HEATER CARDS — side-by-side big cards, each self-contained
    # =========================================================
    def _build_heater_row(self):
        row = Gtk.Box(spacing=8, homogeneous=True,
                      hexpand=True, vexpand=True)
        for h in self.heaters:
            card = self._build_heater_card(h)
            row.pack_start(card, True, True, 0)
        return row

    def _build_heater_card(self, h):
        # The card itself is a Gtk.Box (so we can apply CSS_HEATER_CARD
        # styling to it). All controls live inside.
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8,
                       hexpand=True, vexpand=True)
        self._apply_css(card, CSS_HEATER_CARD)

        # ---- title row: icon + name -------------------------
        title_row = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
        try:
            img = self._gtk.Image(h['icon'],
                                  self._gtk.img_scale * 0.55,
                                  self._gtk.img_scale * 0.55)
            title_row.pack_start(img, False, False, 0)
        except Exception:
            pass
        title = Gtk.Label()
        title.set_markup(
            f'<span size="medium" weight="bold" color="{SUBTEXT}">'
            f'{h["name"].upper()}</span>')
        title_row.pack_start(title, False, False, 0)
        card.pack_start(title_row, False, False, 0)

        # ---- inline current / target on ONE line -----------
        # Single combined readout: e.g. "44° / 240°"
        # Current = xx-large + bold; "/" = small dim; target = large + green.
        # When target is 0, show "off" in dim grey instead of "0°".
        readout = Gtk.Label()
        readout.set_markup(
            f'<span size="48000" weight="bold" color="{WHITE}">--°</span>'
            f'<span size="x-large" color="{SUBTEXT}"> / </span>'
            f'<span size="x-large" weight="bold" color="{DIM}">off</span>')
        readout.set_halign(Gtk.Align.CENTER)
        card.pack_start(readout, True, True, 0)

        # ---- −/+ buttons row, symmetric weight -------------
        # Same outline weight on both; direction is conveyed by icon colour
        # only (red minus / green plus), not by border emphasis.
        pm_row = Gtk.Box(spacing=8, homogeneous=True, margin_top=self._scaled_h(6))

        minus = Gtk.Button()
        ml = Gtk.Label()
        ml.set_markup(
            f'<span size="xx-large" weight="bold" color="{ERROR}">−</span>')
        minus.add(ml)
        minus.set_size_request(self._scaled_w(-1), self._scaled_h(64))
        minus.connect("clicked", self._on_adjust, h, "-")
        self._apply_css(minus, CSS_PM_BUTTON)
        pm_row.pack_start(minus, True, True, 0)

        plus = Gtk.Button()
        pl = Gtk.Label()
        pl.set_markup(
            f'<span size="xx-large" weight="bold" color="{GREEN}">+</span>')
        plus.add(pl)
        plus.set_size_request(self._scaled_w(-1), self._scaled_h(64))
        plus.connect("clicked", self._on_adjust, h, "+")
        self._apply_css(plus, CSS_PM_BUTTON)
        pm_row.pack_start(plus, True, True, 0)
        card.pack_start(pm_row, False, False, 0)

        # Stash widget ref for live updates (single combined readout now)
        self.heater_cards[h['key']] = {'readout': readout}
        return card

    # =========================================================
    # SHARED STEP PICKER (Step (°C): 1 / 5 / 10 / 25)
    # =========================================================
    def _build_delta_row(self):
        wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        title = Gtk.Label()
        title.set_markup(
            f'<span size="small" color="{SUBTEXT}">Step (°C)</span>')
        title.set_halign(Gtk.Align.START)
        title.set_margin_start(8)
        title.set_margin_top(2)
        wrap.pack_start(title, False, False, 0)

        row = Gtk.Box(spacing=4, homogeneous=True,
                      margin_start=self._scaled_w(6), margin_end=self._scaled_w(6))
        for d in DEFAULT_DELTAS:
            btn = Gtk.Button()
            lbl = Gtk.Label()
            lbl.set_markup(
                f'<span size="large" weight="bold">{d}</span>')
            btn.add(lbl)
            btn.set_size_request(self._scaled_w(-1), self._scaled_h(50))
            btn.connect("clicked", self._on_delta, d)
            row.pack_start(btn, True, True, 0)
            self.delta_btns[d] = btn
        wrap.pack_start(row, False, False, 0)
        self._refresh_delta_selection()
        return wrap

    def _refresh_delta_selection(self):
        for d, btn in self.delta_btns.items():
            self._apply_css(btn,
                CSS_PILL_SELECTED if d == self.delta else CSS_PILL)

    def _on_delta(self, w, d):
        self.delta = d
        self._refresh_delta_selection()

    # =========================================================
    # PRESET ROW — Cooldown + PLA/PETG/ABS/...
    # =========================================================
    def _build_preset_row(self):
        wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        title = Gtk.Label()
        title.set_markup(
            f'<span size="small" color="{SUBTEXT}">Material preset</span>')
        title.set_halign(Gtk.Align.START)
        title.set_margin_start(8)
        title.set_margin_top(4)
        wrap.pack_start(title, False, False, 0)

        row = Gtk.Box(spacing=4, homogeneous=True,
                      margin_start=self._scaled_w(6), margin_end=self._scaled_w(6))

        # Cooldown — destructive style
        cd = Gtk.Button()
        cd_lbl = Gtk.Label()
        cd_lbl.set_markup(
            f'<span size="medium" weight="bold" color="{ERROR}">'
            f'Cooldown</span>')
        cd.add(cd_lbl)
        cd.set_size_request(self._scaled_w(-1), self._scaled_h(56))
        cd.connect("clicked", self._on_cooldown)
        self._apply_css(cd, CSS_CARD_DANGER)
        row.pack_start(cd, True, True, 0)

        # User's preheat profiles
        for option in self.preheats:
            if option == "cooldown":
                continue
            btn = Gtk.Button()
            lbl = Gtk.Label()
            lbl.set_markup(
                f'<span size="medium" weight="bold" color="{WHITE}">'
                f'{option}</span>')
            btn.add(lbl)
            btn.set_size_request(self._scaled_w(-1), self._scaled_h(56))
            btn.connect("clicked", self._on_preset, option)
            self._apply_css(btn, CSS_PILL)
            row.pack_start(btn, True, True, 0)

        wrap.pack_start(row, False, False, 0)
        return wrap

    # =========================================================
    # ACTIONS
    # =========================================================
    def _on_adjust(self, w, heater, direction):
        try:
            target = float(self._printer.get_stat(heater['key'], "target") or 0)
        except Exception:
            target = 0.0
        delta = int(self.delta)
        if direction == "+":
            target += delta
        else:
            target = max(0, target - delta)

        try:
            cfg = self._printer.get_config_section(heater['key'])
            max_temp = int(float(cfg.get("max_temp", 300)))
            if target > max_temp:
                target = max_temp
                self._screen.show_popup_message(
                    _("Capped at max_temp: %d°") % max_temp)
        except Exception:
            pass

        self._set_heater_target(heater, int(target))

    def _on_cooldown(self, w):
        for h in self.heaters:
            self._set_heater_target(h, 0)

    def _on_preset(self, w, option):
        try:
            preheat = self._screen._config.get_preheat_options().get(option, {})
        except Exception:
            preheat = {}
        for heater in self.heaters:
            target = self._preheat_target_for_heater(preheat, heater)
            if target is not None:
                self._set_heater_target(heater, target)

    @staticmethod
    def _preheat_target_for_heater(preheat, heater):
        if not preheat:
            return None
        candidates = []
        if heater['type'] == 'tool':
            candidates = ['extruder']
        elif heater['type'] == 'bed':
            candidates = ['heater_bed']
        elif heater['type'] == 'generic':
            candidates = [heater['device'].split(' ', 1)[-1]]
        for k in candidates:
            v = preheat.get(k)
            if v is not None:
                try:
                    return int(float(v))
                except (TypeError, ValueError):
                    pass
        return None

    def _set_heater_target(self, heater, target):
        try:
            if heater['type'] == 'tool':
                num = self._printer.get_tool_number(heater['device'])
                self._screen._ws.klippy.set_tool_temp(num, int(target))
            elif heater['type'] == 'bed':
                self._screen._ws.klippy.set_bed_temp(int(target))
            elif heater['type'] == 'generic':
                name = heater['device'].split(' ', 1)[-1]
                self._screen._ws.klippy.set_heater_temp(name, int(target))
            self._printer.set_stat(heater['key'], {"target": int(target)})
        except Exception as e:
            logging.exception("set heater target failed: %s", e)

    # =========================================================
    # LIVE UPDATES
    # =========================================================
    def activate(self):
        if self.update_timer is None:
            self.update_timer = GLib.timeout_add_seconds(1, self._tick)
        self._refresh_temps()

    def deactivate(self):
        if self.update_timer is not None:
            GLib.source_remove(self.update_timer)
            self.update_timer = None

    def _tick(self):
        self._refresh_temps()
        return True

    def _refresh_temps(self):
        for h in self.heaters:
            try:
                cur = self._printer.get_stat(h['key'], "temperature")
                tgt = self._printer.get_stat(h['key'], "target")
            except Exception:
                continue
            cardw = self.heater_cards.get(h['key'])
            if not cardw or cur is None:
                continue

            # Current-temp colour:
            #   GREEN if at target (within 2°)
            #   WARN (yellow) while ramping up to a non-zero target
            #   WHITE if idle (no target set)
            if tgt and tgt > 0:
                cur_color = GREEN if abs(cur - tgt) <= 2 else WARN
                tgt_part = (
                    f'<span size="x-large" weight="bold" color="{GREEN}">'
                    f'{tgt:.0f}°</span>'
                )
            else:
                cur_color = WHITE
                tgt_part = (
                    f'<span size="x-large" weight="bold" color="{DIM}">'
                    f'off</span>'
                )

            cardw['readout'].set_markup(
                f'<span size="48000" weight="bold" color="{cur_color}">'
                f'{cur:.0f}°</span>'
                f'<span size="x-large" color="{SUBTEXT}"> / </span>'
                f'{tgt_part}')

    def process_update(self, action, data):
        if action != "notify_status_update":
            return
        if any(k in data for k in (h['key'] for h in self.heaters)):
            self._refresh_temps()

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
