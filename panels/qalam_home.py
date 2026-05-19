"""
3DISM QALAM — Home Screen
Bambu-lab inspired, green-on-black, clean cards.
Copyright (C) 2025  3DISM
"""

import logging

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk, GLib, Pango
from panels.menu import Panel as MenuPanel

try:
    from ks_includes.sdbus_nm import SdbusNm
    NETWORK_AVAILABLE = True
except Exception:
    NETWORK_AVAILABLE = False

GREEN = "#22c55e"
GREEN_DARK = "#16a34a"
DIM = "#555"
WHITE = "#e5e7eb"
SUBTEXT = "#94a3b8"
WARN = "#facc15"
ERROR = "#ef4444"
CARD_BG = "#1e1e1e"
CARD_BG_HI = "#2a2a2a"
CARD_BORDER = "#333"


# ─── Global theme overrides — installed once at startup ────────────────────
# Two responsibilities:
#   1. Strip the white background that the base KS theme paints on bare
#      Gtk.Label widgets (the "qalam-clear-bg" class flag).
#   2. Re-skin every default `_gtk.Dialog(...)` popup so the KS-wide
#      yes/no-style confirms (Save Z, Are you sure, etc.) match our theme
#      instead of looking like stock KlipperScreen.
# Registers at PRIORITY_USER so it wins against the active theme bundle.
def _install_theme_overrides_once():
    if getattr(_install_theme_overrides_once, "_done", False):
        return
    try:
        prov = Gtk.CssProvider()
        prov.load_from_data(
            # Per-label color helpers (mirror fine_tune/job_status set)
            b"label.qalam-clear-bg, .qalam-clear-bg label {"
            b"  background-color: transparent;"
            b"  background-image: none;"
            b"  box-shadow: none;"
            b"  text-shadow: none;"
            b"}"
            # ── Dialog skin ──────────────────────────────────────────
            # `.dialog` is the class KlippyGtk adds to every popup. The
            # stock theme paints it with `@text-inv` (white) — we flip
            # it to our card colour and tighten the border.
            b".dialog, dialog, dialog window, dialog box, dialog viewport {"
            b"  background-color: #1e1e1e;"
            b"  background-image: none;"
            b"  border: 1px solid #333;"
            b"  border-radius: 12px;"
            b"  color: #e5e7eb;"
            b"}"
            b".dialog label, dialog label {"
            b"  color: #e5e7eb;"
            b"  background-color: transparent;"
            b"  background-image: none;"
            b"  text-shadow: none;"
            b"}"
            # The button classes KS adds based on the per-button `style`
            # field: dialog-default (positive), dialog-error (cancel /
            # destructive), dialog-info (neutral). We override them all.
            b"button.dialog-default, .dialog-default {"
            b"  background-color: #1e1e1e;"
            b"  background-image: none;"
            b"  border: 2px solid #22c55e;"
            b"  border-radius: 12px;"
            b"  color: #22c55e;"
            b"  padding: 6px;"
            b"  text-shadow: none;"
            b"}"
            b"button.dialog-default:active, .dialog-default:active {"
            b"  background-color: #2a2a2a;"
            b"}"
            b"button.dialog-error, .dialog-error {"
            b"  background-color: #1e1e1e;"
            b"  background-image: none;"
            b"  border: 2px solid #ef4444;"
            b"  border-radius: 12px;"
            b"  color: #ef4444;"
            b"  padding: 6px;"
            b"  text-shadow: none;"
            b"}"
            b"button.dialog-error:active, .dialog-error:active {"
            b"  background-color: #2a2a2a;"
            b"}"
            b"button.dialog-info, .dialog-info {"
            b"  background-color: #1e1e1e;"
            b"  background-image: none;"
            b"  border: 1px solid #94a3b8;"
            b"  border-radius: 12px;"
            b"  color: #e5e7eb;"
            b"  padding: 6px;"
            b"  text-shadow: none;"
            b"}"
            b"button.dialog-info:active, .dialog-info:active {"
            b"  background-color: #2a2a2a;"
            b"}"
            # ── Catch-all for any dialog button whose style class we
            # didn't list above (e.g. dialog-warning, dialog-secondary).
            # Sets a sensible neutral dark base; specific class overrides
            # above still win because of selector specificity.
            b"dialog button {"
            b"  background-color: #1e1e1e;"
            b"  background-image: none;"
            b"  border: 1px solid #94a3b8;"
            b"  border-radius: 12px;"
            b"  color: #e5e7eb;"
            b"  padding: 6px;"
            b"  text-shadow: none;"
            b"}"
            b"dialog button:active {"
            b"  background-color: #2a2a2a;"
            b"}"
            # ── Splash screen dark bg ────────────────────────────────
            # The splash panel doesn't render a card grid, so the
            # theme-painted light grey bleeds through the area between
            # its content widgets. Tag splash content with this class
            # to force the qalam card-bg colour. Scoped: only the
            # tagged element itself, NOT every descendant (descendants
            # have their own cards / pills with explicit backgrounds).
            b".qalam-splash-bg {"
            b"  background-color: #1e1e1e;"
            b"  background-image: none;"
            b"}"
        )
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), prov,
            Gtk.STYLE_PROVIDER_PRIORITY_USER)
        _install_theme_overrides_once._done = True
    except Exception as e:
        logging.exception("install theme overrides failed: %s", e)

CSS_CARD = (
    f"button {{"
    f"  background: {CARD_BG};"
    f"  border: 1px solid {CARD_BORDER};"
    f"  border-radius: 12px;"
    f"  padding: 4px;"
    f"}}"
    f" button:active {{ background: #2a2a2a; }}"
)

CSS_TEMP_CARD = (
    f"box {{"
    f"  background: {CARD_BG};"
    f"  border: 1px solid {CARD_BORDER};"
    f"  border-radius: 10px;"
    f"  padding: 6px 10px;"
    f"}}"
)


class Panel(MenuPanel):

    # ── 3DISM PANEL RESCALE v3 — runtime adaptation for non-1024×600 LCDs ──
    # Marker: _qalam_rescale_v3
    def _scaled_h(self, h):
        """Scale a hardcoded pixel height to the runtime screen.
        Reference design: 1024×600. On screens <600px tall, applies an
        extra 0.875 compression factor on top of the ratio to compensate
        for non-text overhead (CSS padding, fixed spacing) that doesn't
        shrink with the font auto-sizing."""
        if not hasattr(self, '_qalam_h_scale'):
            sh = getattr(self._screen, 'height', 600)
            self._qalam_h_scale = 1.0 if sh >= 600 else (sh / 600.0) * 0.875
        return int(h * self._qalam_h_scale) if h > 0 else h

    def _scaled_w(self, w):
        """Scale a hardcoded pixel width to the runtime screen.
        Reference design: 1024×600. Same compression rule as _scaled_h."""
        if not hasattr(self, '_qalam_w_scale'):
            sw = getattr(self._screen, 'width', 1024)
            self._qalam_w_scale = 1.0 if sw >= 1024 else (sw / 1024.0) * 0.92
        return int(w * self._qalam_w_scale) if w > 0 else w

    def __init__(self, screen, title, items=None):
        super().__init__(screen, title, items)
        # Install global theme overrides (label-bg + dialog skin).
        # Idempotent; first themed panel to load wins, but every panel
        # installing the same rules is fine because GTK dedupes via the
        # `_done` flag on this function.
        _install_theme_overrides_once()
        self.update_timer = None
        self.led_on = False
        self.sdbus_nm = None
        self.labels = {}

        if NETWORK_AVAILABLE:
            try:
                self.sdbus_nm = SdbusNm(self._popup_cb)
            except Exception:
                pass

        main = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4,
                       hexpand=True, vexpand=True,
                       margin_start=self._scaled_w(6), margin_end=self._scaled_w(6),
                       margin_top=self._scaled_h(4), margin_bottom=self._scaled_h(2))

        # ── ROW 0 (conditional): "Now Printing" banner ───────────────
        # Visible only during printing/paused. Tapping it jumps into
        # the themed job_status panel. Lets the operator answer "what's
        # printing right now?" without leaving the home screen.
        self.print_banner = self._build_print_banner()
        self.print_banner.set_no_show_all(True)
        main.pack_start(self.print_banner, False, False, 0)

        # ── ROW 1: Temperature cards ─────────────────────────────────
        main.pack_start(self._build_temp_row(), False, False, 0)

        # ── ROW 2: 2x3 action grid ──────────────────────────────────
        main.pack_start(self._build_action_grid(), True, True, 0)

        # ── ROW 3: Status bar ────────────────────────────────────────
        main.pack_start(self._build_status_bar(), False, False, 0)

        self.content.add(main)

    # ══════════════════════════════════════════════════════════════════
    # NOW PRINTING BANNER (only shown during printing/paused)
    # ══════════════════════════════════════════════════════════════════

    def _build_print_banner(self):
        # Clickable banner — full width strip across the top.
        btn = Gtk.Button()
        btn.connect("clicked", self._on_banner_clicked)
        # Bambu-yellow border to match the "active job" semantics —
        # green is reserved for "ready" in the status dot.
        self._apply_css(btn,
            f"button {{ background: {CARD_BG};"
            f" border: 2px solid #facc15;"
            f" border-radius: 12px;"
            f" padding: 4px 10px; }}"
            f" button:active {{ background: #2a2a2a; }}")

        row = Gtk.Box(spacing=10, hexpand=True)

        # Left: progress %
        self.labels['banner_pct'] = Gtk.Label()
        self.labels['banner_pct'].set_markup(
            f'<span size="x-large" weight="bold" color="#facc15">0%</span>')
        self.labels['banner_pct'].set_halign(Gtk.Align.START)
        row.pack_start(self.labels['banner_pct'], False, False, 0)

        # Middle: filename (ellipsized)
        self.labels['banner_file'] = Gtk.Label()
        self.labels['banner_file'].set_markup(
            f'<span size="medium" weight="bold" color="{WHITE}">--</span>')
        self.labels['banner_file'].set_halign(Gtk.Align.START)
        self.labels['banner_file'].set_ellipsize(Pango.EllipsizeMode.END)
        self.labels['banner_file'].set_max_width_chars(28)
        row.pack_start(self.labels['banner_file'], True, True, 0)

        # Right: state pill ("PRINTING" / "PAUSED")
        self.labels['banner_state'] = Gtk.Label()
        self.labels['banner_state'].set_markup(
            f'<span size="small" weight="bold" color="#facc15">PRINTING</span>')
        self.labels['banner_state'].set_halign(Gtk.Align.END)
        row.pack_end(self.labels['banner_state'], False, False, 0)

        btn.add(row)
        return btn

    def _on_banner_clicked(self, w):
        try:
            self._screen.show_panel("job_status", _("Job Status"))
        except Exception:
            logging.exception("banner click → job_status failed")

    def _refresh_banner(self):
        """Show/hide the now-printing banner based on print_stats state."""
        if not hasattr(self, 'print_banner'):
            return
        state = self._printer.state or ""
        # KS exposes printing/paused as printer.state during a job.
        is_active = state in ("printing", "paused")
        if is_active:
            try:
                # progress 0..1 from virtual_sdcard
                p = self._printer.get_stat("virtual_sdcard", "progress")
                p = float(p) if p is not None else 0.0
                pct = max(0, min(100, int(round(p * 100))))
            except Exception:
                pct = 0
            try:
                fname = self._printer.get_stat("print_stats", "filename") or ""
                fname = fname.rsplit('.', 1)[0] if '.' in fname else fname
            except Exception:
                fname = ""
            colour = "#facc15" if state == "paused" else "#22c55e"
            label = "PAUSED" if state == "paused" else "PRINTING"
            self.labels['banner_pct'].set_markup(
                f'<span size="x-large" weight="bold" color="{colour}">{pct}%</span>')
            self.labels['banner_file'].set_markup(
                f'<span size="medium" weight="bold" color="{WHITE}">'
                f'{GLib.markup_escape_text(fname or "—")}</span>')
            self.labels['banner_state'].set_markup(
                f'<span size="small" weight="bold" color="{colour}">{label}</span>')
            self.print_banner.show()
            self.print_banner.show_all()
        else:
            self.print_banner.hide()

    # ══════════════════════════════════════════════════════════════════
    # TEMP ROW — 3 cards
    # ══════════════════════════════════════════════════════════════════

    def _build_temp_row(self):
        row = Gtk.Box(spacing=6, homogeneous=True)

        for key, icon, name in [
            ("hotend", "extruder", "Hotend"),
            ("bed", "bed", "Bed"),
            ("chamber", "heat-up", "Chamber"),
        ]:
            # Clickable button styled as a card
            btn = Gtk.Button()
            btn.connect("clicked", self._on_temp_clicked)
            self._apply_css(btn,
                            f"button {{ background: {CARD_BG};"
                            f" border: 1px solid {CARD_BORDER};"
                            f" border-radius: 10px; padding: 2px 8px; }}"
                            f" button:active {{ background: #2a2a2a; }}")

            inner = Gtk.Box(spacing=4, halign=Gtk.Align.CENTER)
            img = self._gtk.Image(icon, self._gtk.img_scale * 0.5,
                                  self._gtk.img_scale * 0.5)
            inner.pack_start(img, False, False, 0)

            lbl = Gtk.Label()
            lbl.set_markup(
                f'<span size="small" color="{DIM}">{name} </span>'
                f'<span color="{WHITE}"><b>--</b></span>')
            inner.pack_start(lbl, False, False, 0)

            btn.add(inner)
            self.labels[f'{key}_lbl'] = lbl
            row.pack_start(btn, True, True, 0)

        return row

    def _on_temp_clicked(self, w):
        # Route to themed temperature panel — tracking the legacy stock
        # `temperature` panel was an oversight from when qalam_home was
        # written (only qalam_bed_level + qalam_home existed at that time).
        self._screen.show_panel("qalam_temperature", _("Temperature"))

    # ══════════════════════════════════════════════════════════════════
    # ACTION GRID — 2 rows x 3 cols
    # ══════════════════════════════════════════════════════════════════

    def _build_action_grid(self):
        grid = Gtk.Grid(row_homogeneous=True, column_homogeneous=True,
                        row_spacing=4, column_spacing=4,
                        hexpand=True, vexpand=True)

        actions = [
            # Row 0
            ("files",    _("Print"),    self._on_print,    0, 0),
            ("move",     _("Move"),     self._on_move,     1, 0),
            ("filament", _("Filament"), self._on_filament, 2, 0),
            # Row 1
            ("light",    _("LED"),      self._toggle_led,  0, 1),
            ("network",  _("WiFi"),     self._on_wifi,     1, 1),
            ("settings", _("More"),     self._on_more,     2, 1),
        ]

        for icon, label, cb, col, row in actions:
            btn = self._gtk.Button(icon, label, None, self.bts * 1.0)
            btn.connect("clicked", cb)
            btn.set_hexpand(True)
            btn.set_vexpand(True)
            self._apply_css(btn, CSS_CARD)

            if icon == "light":
                self.led_btn = btn

            grid.attach(btn, col, row, 1, 1)

        return grid

    # ══════════════════════════════════════════════════════════════════
    # STATUS BAR
    # ══════════════════════════════════════════════════════════════════

    def _build_status_bar(self):
        bar = Gtk.Box(spacing=6, margin_start=self._scaled_w(6), margin_end=self._scaled_w(10),
                      margin_bottom=self._scaled_h(4))

        # Green dot + state
        self.labels['state'] = Gtk.Label()
        self.labels['state'].set_markup(
            f'<span color="{GREEN}">●</span>  '
            f'<span size="small" color="{WHITE}">Ready</span>')
        bar.pack_start(self.labels['state'], False, False, 0)

        bar.pack_start(Gtk.Label(hexpand=True), True, True, 0)

        # WiFi SSID
        self.labels['wifi'] = Gtk.Label()
        self.labels['wifi'].set_markup(
            f'<span size="small" color="{DIM}">WiFi: --</span>')
        bar.pack_end(self.labels['wifi'], False, False, 0)

        # IP
        self.labels['ip'] = Gtk.Label()
        self.labels['ip'].set_markup(
            f'<span size="small" color="{DIM}">--</span>')
        bar.pack_end(self.labels['ip'], False, False, 8)

        return bar

    # ══════════════════════════════════════════════════════════════════
    # NAVIGATION
    # ══════════════════════════════════════════════════════════════════
    # All routes below intentionally point at qalam_* themed panels.
    # The earlier version of qalam_home routed Print → "gcodes",
    # Move → "move", Filament → "extrude", More → default "menu" with
    # custom items — bypassing the rest of the themed panel set as it
    # was built. WiFi is the one exception: there's no themed
    # qalam_network panel yet, so it stays on the stock `network`
    # panel until/unless we build one.

    def _on_print(self, w):
        self._screen.show_panel("qalam_print", _("Print"))

    def _on_move(self, w):
        self._screen.show_panel("qalam_move", _("Move"))

    def _on_filament(self, w):
        self._screen.show_panel("qalam_filament", _("Filament"))

    def _on_wifi(self, w):
        # 3DISM ROUTE-01 (patched 2026-05-17): WiFi card -> stock network panel.
        # qalam_remote_access is cloud-pairing only, not WiFi management.
        # Stock KS network panel has the actual WiFi connect/scan/forget UI.
        self._screen.show_panel("network", _("WiFi"))

    def _on_more(self, w):
        # Direct hop to the themed More menu — was previously going
        # through the default `menu` loader with a hand-rolled items
        # list, which mixed default + themed targets.
        self._screen.show_panel("qalam_more", _("More"))

    # ══════════════════════════════════════════════════════════════════
    # LED
    # ══════════════════════════════════════════════════════════════════

    def _toggle_led(self, w):
        self._screen._ws.klippy.gcode_script("TOGGLE_LED")
        self.led_on = not self.led_on
        self._style_led()

    def _style_led(self):
        if not hasattr(self, 'led_btn'):
            return
        if self.led_on:
            self._apply_css(self.led_btn,
                            f"button {{ background: {GREEN}; border: 1px solid {GREEN};"
                            f" border-radius: 12px; }}"
                            f" button:active {{ background: #16a34a; }}")
        else:
            self._apply_css(self.led_btn, CSS_CARD)

    # ══════════════════════════════════════════════════════════════════
    # LIVE UPDATES
    # ══════════════════════════════════════════════════════════════════

    def activate(self):
        if self.update_timer is None:
            self.update_timer = GLib.timeout_add_seconds(2, self._tick)

    def deactivate(self):
        if self.update_timer is not None:
            GLib.source_remove(self.update_timer)
            self.update_timer = None

    def _tick(self):
        self._refresh_temps()
        self._refresh_state()
        self._refresh_banner()
        self._refresh_net()
        self._refresh_led()
        return True

    def _refresh_temps(self):
        self._set_temp("hotend", "Hotend", "extruder")
        self._set_temp("bed", "Bed", "heater_bed")
        for dev in self._printer.get_temp_devices():
            if "chamber" in dev.lower():
                t = self._printer.get_stat(dev, "temperature")
                tgt = self._printer.get_stat(dev, "target")
                if t is not None:
                    val = f"{t:.0f}/{tgt:.0f}°" if tgt and tgt > 0 else f"{t:.0f}°"
                    self.labels['chamber_lbl'].set_markup(
                        f'<span size="small" color="{DIM}">Chamber </span>'
                        f'<span color="{WHITE}"><b>{val}</b></span>')
                break

    def _set_temp(self, key, name, device):
        t = self._printer.get_stat(device, "temperature")
        tgt = self._printer.get_stat(device, "target")
        if t is not None:
            val = f"{t:.0f}/{tgt:.0f}°" if tgt and tgt > 0 else f"{t:.0f}°"
            self.labels[f'{key}_lbl'].set_markup(
                f'<span size="small" color="{DIM}">{name} </span>'
                f'<span color="{WHITE}"><b>{val}</b></span>')

    def _refresh_state(self):
        state = self._printer.state
        colors = {"ready": GREEN, "idle": GREEN, "standby": GREEN,
                  "printing": "#facc15", "paused": "#f97316",
                  "error": "#ef4444", "shutdown": "#ef4444"}
        c = colors.get(state, DIM)
        name = (state or "unknown").title()
        self.labels['state'].set_markup(
            f'<span color="{c}">●</span>  '
            f'<span size="small" color="{WHITE}">{name}</span>')

    def _refresh_net(self):
        if not self.sdbus_nm:
            return
        try:
            ip = self.sdbus_nm.get_ip_address()
            if ip and ip != "?":
                self.labels['ip'].set_markup(
                    f'<span size="small" color="{WHITE}">{ip}</span>')
        except Exception:
            pass
        try:
            ssid = None
            if hasattr(self.sdbus_nm, 'get_connected_ssid'):
                ssid = self.sdbus_nm.get_connected_ssid()
            elif hasattr(self.sdbus_nm, 'wifi_ssid'):
                ssid = self.sdbus_nm.wifi_ssid
            if ssid:
                self.labels['wifi'].set_markup(
                    f'<span size="small" color="{WHITE}">WiFi: {ssid}</span>')
        except Exception:
            pass

    def _refresh_led(self):
        try:
            macro = self._printer.get_stat("gcode_macro TOGGLE_LED")
            if macro:
                new = bool(int(macro.get("led_state", 0)))
                if new != self.led_on:
                    self.led_on = new
                    self._style_led()
        except Exception:
            pass

    def process_update(self, action, data):
        if action == "notify_status_update":
            if "idle_timeout" in data or "print_stats" in data \
                    or "virtual_sdcard" in data:
                self._refresh_state()
                self._refresh_banner()

    def _popup_cb(self, msg, level=3):
        self._screen.show_popup_message(msg, level)

    @staticmethod
    def _apply_css(widget, css_str):
        try:
            p = Gtk.CssProvider()
            p.load_from_data(css_str.encode())
            widget.get_style_context().add_provider(
                p, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        except Exception:
            pass
