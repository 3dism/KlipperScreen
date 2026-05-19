"""
3DISM QALAM — Splash Screen (themed drop-in replacement)
Bambu-lab inspired, green-on-black, clean cards. Matches qalam_home.

Replaces the default KlipperScreen splash_screen.py with a themed
boot/connecting/error screen. Preserves the upstream contract:

  - same module path (panels/splash_screen.py)
  - same Panel class + same public methods that screen.py calls into
    (update_text, show_restart_buttons, activate, check_power_status,
     plus the action callbacks: firmware_restart, restart_klipper,
     retry, reboot_poweroff, reboot_poweroff_confirm, add_power_button)

Layout:
  ┌──────────────────────────────────────────────────────┐
  │                                                      │
  │              [klipper logo  / QALAM]                 │
  │                  3DISM QALAM                         │
  │                                                      │
  │         ╔════════════════════════════════╗           │
  │         ║ ● Initializing printer…        ║           │
  │         ╚════════════════════════════════╝           │
  │                                                      │
  │   [Klipper Restart][FW Restart][Menu][Retry]         │
  └──────────────────────────────────────────────────────┘
Copyright (C) 2026  3DISM
"""

import logging
import os

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk, Pango
from ks_includes.screen_panel import ScreenPanel


# ─── Global splash + base_panel theme overrides ─────────────────────────────
# Two responsibilities:
#   1. Apply a dark fill for the splash content area (the
#      `.qalam-splash-bg` class — same name qalam_home reserves).
#   2. Patch the KlipperScreen base_panel `.title_bar` so that on
#      bezel'd LCDs (e.g. the 1024x600 panel on .95) the title text
#      isn't clipped at the screen's top edge — bump min-height +
#      add a touch of vertical padding. Affects every panel that
#      uses the standard base_panel titlebar; cleanest "global" fix.
#
# Idempotent — installs once per process, loaded from the splash so
# it's active from the very first frame KlipperScreen renders.
def _install_global_theme_once():
    if getattr(_install_global_theme_once, "_done", False):
        return
    try:
        prov = Gtk.CssProvider()
        prov.load_from_data(
            # ── Splash dark bg — matches the rest of the qalam theme ──
            # Cover every level of the GTK widget hierarchy KS uses on
            # the splash: window itself, the .background class GTK
            # 3.20+ adds, the EventBox we wrap our content in, and the
            # `.content` class on screen_panel.py's content Box. We
            # write `.qalam-splash-bg` once on bg_eb + self.content;
            # this CSS handles the rest of the cascade.
            b"window.qalam-splash-bg, "
            b".qalam-splash-bg, "
            b".qalam-splash-bg > box, "
            b".qalam-splash-bg > eventbox, "
            b"eventbox.qalam-splash-bg, "
            b"box.qalam-splash-bg, "
            b"box.content.qalam-splash-bg {"
            b"  background-color: #1e1e1e;"
            b"  background-image: none;"
            b"}"
            b".qalam-splash-bg label {"
            b"  background-color: transparent;"
            b"  background-image: none;"
            b"  text-shadow: none;"
            b"}"
            # ── Global title-bar fix ──────────────────────────────────
            # KlipperScreen's base_panel renders the panel title in a
            # Gtk.Box with class `.title_bar`. On rotated 1024x600
            # panels the LCD bezel hides the framebuffer's top ~10-14px,
            # which clips the title's ascender. Give the title bar
            # explicit vertical padding + a min-height so its content
            # is centred well below the bezel line.
            b".title_bar {"
            b"  min-height: 56px;"
            b"  padding-top: 18px;"
            b"  padding-bottom: 6px;"
            b"  margin-top: 6px;"
            b"}"
            # Also pad the inner title label directly — base_panel's
            # `valign=CENTER` distributes free space evenly, so we
            # need the label itself to claim some top space too.
            b".title_bar label {"
            b"  background-color: transparent;"
            b"  background-image: none;"
            b"  text-shadow: none;"
            b"  padding-top: 4px;"
            b"  margin-top: 2px;"
            b"}"
        )
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), prov,
            Gtk.STYLE_PROVIDER_PRIORITY_USER)
        _install_global_theme_once._done = True
    except Exception as e:
        logging.exception("install global theme overrides failed: %s", e)


# ─── Design language (mirrors qalam_home) ────────────────────────────────
GREEN       = "#22c55e"
GREEN_DARK  = "#16a34a"
WHITE       = "#e5e7eb"
SUBTEXT     = "#94a3b8"
WARN        = "#facc15"
ERROR       = "#ef4444"
CARD_BG     = "#1e1e1e"
CARD_BG_HI  = "#2a2a2a"
CARD_BORDER = "#333"

# Status pill — large, slightly padded, matches the rest of the UI.
CSS_STATUS_PILL = (
    f"box {{"
    f"  background: {CARD_BG};"
    f"  border: 1px solid {CARD_BORDER};"
    f"  border-radius: 14px;"
    f"  padding: 10px 18px;"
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
CSS_BTN_WARN = (
    f"button {{"
    f"  background: {CARD_BG};"
    f"  border: 2px solid {WARN};"
    f"  border-radius: 12px;"
    f"  padding: 4px;"
    f"  color: {WARN};"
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


def _strip_label_bg(label):
    """Remove the KS theme's white label-bg via per-widget USER provider —
    same approach as in fine_tune.py / job_status.py."""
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


def _apply_css(widget, css_str):
    try:
        p = Gtk.CssProvider()
        p.load_from_data(css_str.encode())
        widget.get_style_context().add_provider(
            p, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    except Exception:
        pass


def _apply_css_user(widget, css_str):
    """Higher-priority variant — beats the active KS theme. Use when
    the rule needs to override a theme-painted background or border."""
    try:
        p = Gtk.CssProvider()
        p.load_from_data(css_str.encode())
        widget.get_style_context().add_provider(
            p, Gtk.STYLE_PROVIDER_PRIORITY_USER)
    except Exception:
        pass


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
        super().__init__(screen, title)

        # Install global splash + title-bar theme overrides at USER
        # priority. Idempotent; safe even if qalam_home.py also calls
        # its own _install_theme_overrides_once() later.
        _install_global_theme_once()

        # Tag the KlipperScreen toplevel window with `qalam-splash-bg`
        # so the dark fill paints across the full window — including
        # the panel content area outside our bg_eb wrapper.
        # `self._screen` IS the Gtk.Window in this build.
        try:
            self._screen.get_style_context().add_class("qalam-splash-bg")
        except Exception:
            pass

        # ── Screen-aware sizing ──────────────────────────────────────
        # The 0.32-of-content-height logo + 36pt brand + tall status
        # pill + tall buttons combination was sized for ~1024x768.
        # On 1024x600 it overflows: title clips at top, status text
        # spills past right margin, action row pushed off-bottom.
        # Cap each element by an absolute max AND a fraction of the
        # available content height so the layout fits any panel.
        cw = max(640, int(getattr(self._gtk, "content_width", 1024) or 1024))
        ch = max(360, int(getattr(self._gtk, "content_height", 600) or 600))

        # ── Logo + brand ─────────────────────────────────────────────
        # Reuse KS's bundled `klipper` icon — switching it would mean
        # also shipping a 3DISM-specific SVG into the panel image dir.
        # That's a separate concern; for now use the existing icon and
        # add a strong wordmark below it.
        size = max(56, min(120, int(ch * 0.18)))
        image = self._gtk.Image("klipper", size, size)

        # Brand text scales with screen height. 24pt at 600px content,
        # 32pt at 800px+. Pango size is in 1024ths of a point.
        brand_pt = max(20, min(34, int(ch * 0.040)))
        brand = Gtk.Label()
        brand.set_markup(
            f'<span size="{brand_pt * 1024}" weight="bold" color="{WHITE}">'
            f'3DISM QALAM</span>')
        brand.set_halign(Gtk.Align.CENTER)
        _strip_label_bg(brand)

        tagline = Gtk.Label()
        tagline.set_markup(
            f'<span size="medium" color="{SUBTEXT}">'
            f'Precision · Reliability · Made in Pakistan</span>')
        tagline.set_halign(Gtk.Align.CENTER)
        _strip_label_bg(tagline)

        # ── Status pill (text container) ─────────────────────────────
        # Two key fixes vs the original:
        #   1. set_max_width_chars / set_size_request gives the wrap
        #      engine a finite width to wrap against. Without it,
        #      Pango computes natural-width = "fit on one line", so
        #      long shutdown messages overrun the right margin.
        #   2. ScrolledWindow caps vertical growth + adds a scroll
        #      bar for pathological multi-paragraph errors, so the
        #      action buttons never get pushed off the bottom.
        self.labels["text"] = Gtk.Label(
            wrap=True,
            wrap_mode=Pango.WrapMode.WORD_CHAR,
            halign=Gtk.Align.CENTER,
            valign=Gtk.Align.CENTER,
            xalign=0.5,
        )
        self.labels["text"].set_markup(
            f'<span size="large" color="{WHITE}">'
            f'Initializing printer…</span>')
        self.labels["text"].set_max_width_chars(42)
        self.labels["text"].set_line_wrap(True)
        _strip_label_bg(self.labels["text"])

        # Cap status text vertical growth so buttons stay visible even
        # for long klippy shutdown reasons.
        text_scroll = Gtk.ScrolledWindow()
        text_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        try:
            text_scroll.set_min_content_height(min(80, max(60, int(ch * 0.12))))
            text_scroll.set_max_content_height(min(180, max(110, int(ch * 0.28))))
            text_scroll.set_propagate_natural_height(True)
        except Exception:
            pass
        text_scroll.add(self.labels["text"])
        # Transparent the scroll viewport so card colour shows through.
        _apply_css_user(
            text_scroll,
            "scrolledwindow, scrolledwindow viewport {"
            "  background-color: transparent;"
            "  background-image: none;"
            "}")

        status_pill = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                              spacing=4, hexpand=False, vexpand=False)
        _apply_css(status_pill, CSS_STATUS_PILL)
        status_pill.set_halign(Gtk.Align.CENTER)
        # Cap pill width: leave breathing room on both sides AND avoid
        # the KS left sidebar overlap.
        status_pill.set_size_request(min(720, max(440, cw - 240)), -1)
        status_pill.pack_start(text_scroll, True, True, 0)

        # Center column: logo · brand · tagline · status
        center_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                             spacing=6,
                             hexpand=True, vexpand=True)
        center_col.set_valign(Gtk.Align.CENTER)
        center_col.set_halign(Gtk.Align.CENTER)
        center_col.pack_start(image, False, False, 0)
        center_col.pack_start(brand, False, False, 0)
        center_col.pack_start(tagline, False, False, 0)
        center_col.pack_start(status_pill, False, False, 6)

        # ── Action buttons (bottom row, populated by show_restart_buttons) ─
        # Pre-built so KlipperScreen's existing connect("clicked", ...)
        # contracts stay intact — we just restyle them.
        self.labels["menu"] = self._mk_btn(_("Menu"), CSS_BTN_NEUTRAL)
        self.labels["menu"].connect("clicked",
                                    self._screen._go_to_submenu, "")
        # Shorter labels — full names ("Firmware Restart", "System Shutdown")
        # ellipsize at the 4-button homogeneous width on 1024-wide screens.
        self.labels["restart"] = self._mk_btn(_("Klipper Restart"),
                                              CSS_BTN_PRIMARY)
        self.labels["restart"].connect("clicked", self.restart_klipper)
        self.labels["firmware_restart"] = self._mk_btn(_("FW Restart"),
                                                       CSS_BTN_PRIMARY)
        self.labels["firmware_restart"].connect("clicked",
                                                 self.firmware_restart)
        self.labels["restart_system"] = self._mk_btn(_("Reboot"),
                                                     CSS_BTN_WARN)
        self.labels["restart_system"].connect("clicked",
                                               self.reboot_poweroff, "reboot")
        self.labels["shutdown"] = self._mk_btn(_("Shutdown"),
                                                CSS_BTN_DANGER)
        self.labels["shutdown"].connect("clicked",
                                         self.reboot_poweroff, "shutdown")
        self.labels["retry"] = self._mk_btn(_("Retry"), CSS_BTN_PRIMARY)
        self.labels["retry"].connect("clicked", self.retry)

        # Action row sized to screen height — 60px tall on a 600px panel,
        # up to 80 on bigger screens.
        action_row_h = max(54, min(80, int(ch * 0.11)))
        # Cap action row width: KS sidebar/header eats ~120px on the left
        # and we want a ~20px margin on the right. On 1024-wide screens
        # this lands at ~780px — 4 buttons of ~190px each.
        action_row_w = min(820, max(560, cw - 220))
        self.labels["actions"] = Gtk.Box(spacing=6, hexpand=False,
                                          vexpand=False, homogeneous=True,
                                          margin_top=self._scaled_h(4))
        self.labels["actions"].set_size_request(action_row_w, action_row_h)
        self.labels["actions"].set_halign(Gtk.Align.CENTER)

        # ── Outer layout ─────────────────────────────────────────────
        # Dark fill comes from the `.qalam-splash-bg` CSS class above
        # (registered at PRIORITY_USER so it beats the KS theme). Tag
        # both the EventBox AND self.content so the colour fills the
        # whole content allocation. NOTE: do NOT call
        # set_app_paintable(True) — that suppresses GTK's automatic
        # CSS background rendering and only the connected `draw`
        # signal would fire. We want CSS to paint, so leave the
        # EventBox in default (theme-paintable) mode.
        # Cairo-painted background. Empirically the simplest approach
        # that reliably wins on this Allwinner H616 + Adwaita stack:
        # KS loads base.css at PRIORITY_APPLICATION which paints
        # `window { background-color: @bg }`, and despite our USER
        # priority overrides the theme's GtkBox/EventBox CSS still
        # leaks the light Adwaita grey through. set_app_paintable +
        # a custom draw handler bypasses the cascade entirely — we
        # paint our colour onto the Cairo context before any GTK
        # render runs, then let the theme paint children on top.
        bg_eb = Gtk.EventBox()
        bg_eb.set_visible_window(True)
        bg_eb.set_hexpand(True)
        bg_eb.set_vexpand(True)
        bg_eb.set_app_paintable(True)
        bg_eb.connect("draw", self._draw_dark_bg)
        bg_eb.get_style_context().add_class("qalam-splash-bg")
        bg_color = Gdk.RGBA()
        bg_color.parse("#1e1e1e")

        # Tighter outer margins on short screens — every pixel counts.
        outer_v = 6 if ch < 640 else 12
        main = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                       spacing=4,
                       margin_start=self._scaled_w(12), margin_end=self._scaled_w(12),
                       margin_top=outer_v, margin_bottom=outer_v,
                       hexpand=True, vexpand=True)
        main.pack_start(center_col, True, True, 0)
        main.pack_end(self.labels["actions"], False, False, 0)
        bg_eb.add(main)
        # Kill any inherited label-bg on descendants AND tag content
        # itself with the splash-bg class so the area outside bg_eb's
        # natural allocation is also filled dark.
        self.content.get_style_context().add_class("qalam-clear-bg")
        self.content.get_style_context().add_class("qalam-splash-bg")
        try:
            self.content.override_background_color(
                Gtk.StateFlags.NORMAL, bg_color)
        except Exception:
            pass

        self.show_restart_buttons()
        # bg_eb wraps `main` and provides the dark fill behind it.
        # Use pack_start with expand+fill (NOT plain `.add`) so bg_eb
        # gets the full content allocation rather than children's
        # natural size — without this, the dark fill renders only as
        # a thin strip behind `main` and the rest of self.content
        # leaks the KS theme's light grey.
        self.content.pack_start(bg_eb, True, True, 0)

    # ─────────────────────────────────────────────────────────────────
    # Cairo draw handler — paints CARD_BG behind everything in the
    # EventBox before GTK draws its children.
    def _draw_dark_bg(self, widget, cr):
        alloc = widget.get_allocation()
        # CARD_BG = #1e1e1e -> RGB normalised 30/255 = 0.117
        cr.set_source_rgb(0x1e / 255, 0x1e / 255, 0x1e / 255)
        cr.rectangle(0, 0, alloc.width, alloc.height)
        cr.fill()
        return False  # let GTK continue drawing children on top

    # ─────────────────────────────────────────────────────────────────
    # Helper to build a themed action button with consistent height.
    def _mk_btn(self, label, css):
        btn = Gtk.Button()
        lbl = Gtk.Label()
        # Drop "medium" -> default-size, allow ellipsization so long
        # button labels ("Firmware Restart") don't widen the button.
        lbl.set_markup(f'<span weight="bold">{label}</span>')
        lbl.set_ellipsize(Pango.EllipsizeMode.END)
        _strip_label_bg(lbl)
        btn.add(lbl)
        # Match the action row height — see __init__'s action_row_h.
        ch = max(360, int(getattr(self._gtk, "content_height", 600) or 600))
        btn_h = max(46, min(72, int(ch * 0.095)))
        btn.set_size_request(-1, btn_h)
        btn.set_hexpand(True)
        _apply_css(btn, css)
        return btn

    # =================================================================
    # PUBLIC API CALLED BY screen.py — same names as upstream
    # =================================================================
    def update_text(self, text):
        # Caller passes plain text (sometimes with line breaks). Wrap in
        # our themed markup so it lands as themed copy.
        try:
            safe = text or ""
            self.labels["text"].set_markup(
                f'<span size="large" color="{WHITE}">'
                f'{Pango.parse_markup_escape_text(safe) if False else safe}'
                f'</span>')
        except Exception:
            self.labels["text"].set_label(str(text))
        self.show_restart_buttons()

    def clear_action_bar(self):
        for child in self.labels["actions"].get_children():
            self.labels["actions"].remove(child)

    def show_restart_buttons(self):
        self.clear_action_bar()
        if self.ks_printer_cfg is not None and self._screen._ws.connected:
            power_devices = self.ks_printer_cfg.get("power_devices", "")
            if power_devices and self._printer.get_power_devices():
                logging.info(f"Associated power devices: {power_devices}")
                self.add_power_button(power_devices)

        if self._screen.initialized:
            self.labels["actions"].add(self.labels["restart"])
            self.labels["actions"].add(self.labels["firmware_restart"])
        else:
            self.labels["actions"].add(self.labels["restart_system"])
            self.labels["actions"].add(self.labels["shutdown"])
        self.labels["actions"].add(self.labels["menu"])
        if (
            self._screen._ws
            and not self._screen._ws.connecting
            or self._screen.reinit_count > self._screen.max_retries
        ):
            self.labels["actions"].add(self.labels["retry"])
        self.labels["actions"].show_all()

    def add_power_button(self, powerdevs):
        self.labels["power"] = self._mk_btn(_("Power On Printer"),
                                              CSS_BTN_WARN)
        self.labels["power"].connect(
            "clicked", self._screen.power_devices, powerdevs, True
        )
        self.check_power_status()
        self.labels["actions"].add(self.labels["power"])

    def activate(self):
        self.check_power_status()

    def check_power_status(self):
        if "power" in self.labels:
            devices = self._printer.get_power_devices()
            if devices is not None:
                for device in devices:
                    if self._printer.get_power_device_status(device) == "off":
                        self.labels["power"].set_sensitive(True)
                        break
                    elif self._printer.get_power_device_status(device) == "on":
                        self.labels["power"].set_sensitive(False)

    # =================================================================
    # ACTION HANDLERS — verbatim from upstream
    # =================================================================
    def firmware_restart(self, widget):
        self._screen._ws.klippy.restart_firmware()

    def restart_klipper(self, widget):
        self._screen._ws.klippy.restart()

    def retry(self, widget):
        logging.debug("User retrying connection")
        self._screen.connect_printer(self._screen.connecting_to_printer)
        self.show_restart_buttons()

    def reboot_poweroff(self, widget, method):
        label = Gtk.Label(wrap=True, hexpand=True, vexpand=True)
        if method == "reboot":
            label.set_label(_("Are you sure you wish to reboot the system?"))
            title = _("Restart")
        else:
            label.set_label(_("Are you sure you wish to shutdown the system?"))
            title = _("Shutdown")
        _strip_label_bg(label)
        buttons = [
            {
                "name": _("Host"),
                "response": Gtk.ResponseType.OK,
                "style": "dialog-info",
            },
            {
                "name": _("Cancel"),
                "response": Gtk.ResponseType.CANCEL,
                "style": "dialog-error",
            },
        ]
        if self._screen._ws.connected:
            buttons.insert(
                1,
                {
                    "name": _("Printer"),
                    "response": Gtk.ResponseType.APPLY,
                    "style": "dialog-warning",
                },
            )
        # Dialog will pick up the global theme override from
        # qalam_home._install_theme_overrides_once.
        self._gtk.Dialog(title, buttons, label,
                         self.reboot_poweroff_confirm, method)

    def reboot_poweroff_confirm(self, dialog, response_id, method):
        self._gtk.remove_dialog(dialog)
        if response_id == Gtk.ResponseType.OK:
            if method == "reboot":
                os.system("systemctl reboot -i")
            else:
                os.system("systemctl poweroff -i")
        elif response_id == Gtk.ResponseType.APPLY:
            if method == "reboot":
                self._screen._ws.send_method("machine.reboot")
            else:
                self._screen._ws.send_method("machine.shutdown")
