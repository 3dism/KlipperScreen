"""
3DISM QALAM - Resume Print (Power-Loss Recovery) Panel
Bambu-lab inspired, green-on-black.

Replaces the old "Resume Print" confirm dialog with a dedicated panel
that shows the recoverable-print state from the EEPROM-backed
[power_loss_recovery] module before the operator commits to resuming.

Layout (per 2026-05-07 simplification request):
  ┌──────────────────────────────────────────┐
  │       ●  Recovery available              │   <- status badge
  ├──────────────────────────────────────────┤
  │              [thumbnail]                 │
  │                                          │
  │            <filename.gcode>              │   <- card
  ├──────────────────────────────────────────┤
  │   [▶ Resume Print]      [✕ Clear]        │   <- 2 actions
  └──────────────────────────────────────────┘

Data source:
  KlipperScreen's `_printer.get_stat()` reads from a hardcoded subscription
  list in `screen.py:ws_subscribe` that does NOT include the nested
  `saved_state` dict the PLR4 module exposes. We bypass that cache and
  hit moonraker's HTTP endpoint directly each tick (~10 ms localhost
  query, perfectly fine for a 1-Hz refresh). Same pattern as
  qalam_filament for live shared-state polling.

Copyright (C) 2026  3DISM
"""

import json
import logging
import os
import urllib.parse as _urlparse
import urllib.request as _urlreq

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import GdkPixbuf, GLib, Gtk, Pango
from ks_includes.screen_panel import ScreenPanel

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

CSS_BADGE_AVAIL = (
    f"box {{"
    f"  background: {CARD_BG};"
    f"  border: 2px solid {GREEN};"
    f"  border-radius: 14px;"
    f"  padding: 10px 22px;"
    f"}}"
)

CSS_BADGE_NONE = (
    f"box {{"
    f"  background: {CARD_BG};"
    f"  border: 1px solid {CARD_BORDER};"
    f"  border-radius: 14px;"
    f"  padding: 10px 22px;"
    f"}}"
)

CSS_THUMB_CARD = (
    f"box {{"
    f"  background: {CARD_BG};"
    f"  border: 1px solid {CARD_BORDER};"
    f"  border-radius: 12px;"
    f"  padding: 10px;"
    f"}}"
)

CSS_PRIMARY_BTN = (
    f"button {{"
    f"  background: {CARD_BG};"
    f"  border: 2px solid {GREEN};"
    f"  border-radius: 12px;"
    f"  padding: 8px;"
    f"}}"
    f" button:active {{ background: {CARD_BG_HI}; }}"
    f" button:disabled {{ border: 1px solid {CARD_BORDER}; }}"
)

CSS_DANGER_BTN = (
    f"button {{"
    f"  background: {CARD_BG};"
    f"  border: 2px solid {ERROR};"
    f"  border-radius: 12px;"
    f"  padding: 6px;"
    f"  color: {ERROR};"
    f"}}"
    f" button:active {{ background: #2a1010; }}"
    f" button:disabled {{ border: 1px solid {CARD_BORDER}; }}"
)


GCODE_ROOT = "/home/qalam/printer_data/gcodes"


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
        title = title or _("Resume Print")
        super().__init__(screen, title)

        self.update_timer = None
        self.badge_box = None
        self.badge_lbl = None
        self.thumb_img = None      # Gtk.Image holding the thumbnail
        self.file_lbl = None       # Gtk.Label below the thumbnail
        self.resume_btn = None
        self.reset_btn = None
        self._last_filename = None  # avoid re-fetching the same thumbnail

        main = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6,
                       margin_start=self._scaled_w(8), margin_end=self._scaled_w(8),
                       margin_top=self._scaled_h(4), margin_bottom=self._scaled_h(4),
                       hexpand=True, vexpand=True)
        main.pack_start(self._build_status_badge(),  False, False, 0)
        main.pack_start(self._build_thumb_card(),    True,  True,  0)
        main.pack_start(self._build_action_row(),    False, False, 0)
        self.content.add(main)

    # =========================================================
    # STATUS BADGE
    # =========================================================
    def _build_status_badge(self):
        wrap = Gtk.Box(halign=Gtk.Align.CENTER)
        self.badge_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                                 spacing=4, halign=Gtk.Align.CENTER)
        self.badge_lbl = Gtk.Label()
        self.badge_lbl.set_markup(
            f'<span size="x-large" weight="bold" color="{SUBTEXT}">'
            f'Checking…</span>')
        self.badge_lbl.set_halign(Gtk.Align.CENTER)
        self.badge_box.pack_start(self.badge_lbl, False, False, 0)
        self._apply_css(self.badge_box, CSS_BADGE_NONE)
        wrap.pack_start(self.badge_box, True, False, 0)
        return wrap

    # =========================================================
    # THUMBNAIL CARD — gcode preview + filename
    # =========================================================
    def _build_thumb_card(self):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4,
                       hexpand=True, vexpand=True,
                       halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        self._apply_css(card, CSS_THUMB_CARD)

        self.thumb_img = Gtk.Image()
        self.thumb_img.set_halign(Gtk.Align.CENTER)
        self.thumb_img.set_valign(Gtk.Align.CENTER)
        # Reserve a sensible square area so the card doesn't collapse
        # when no thumbnail is available. Sized to fit alongside the
        # 56-px titlebar + ~50-px badge + ~62-px button row + outer
        # margins inside a 1024×600 panel without overflow.
        # 3DISM 2026-05-13: reduced 220→180 (with rescale, that's 144 on
        # 800×480) to free vertical room for the Resume/Clear buttons
        # which were clipping at the bottom edge.
        self.thumb_img.set_size_request(self._scaled_w(180), self._scaled_h(180))
        card.pack_start(self.thumb_img, True, True, 0)

        self.file_lbl = Gtk.Label()
        self.file_lbl.set_markup(
            f'<span size="medium" weight="bold" color="{WHITE}">—</span>')
        self.file_lbl.set_halign(Gtk.Align.CENTER)
        self.file_lbl.set_max_width_chars(40)
        self.file_lbl.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        card.pack_start(self.file_lbl, False, False, 0)
        return card

    # =========================================================
    # ACTION ROW — Resume + Clear buttons
    # =========================================================
    def _build_action_row(self):
        bar = Gtk.Box(spacing=8, homogeneous=True,
                      margin_start=self._scaled_w(4), margin_end=self._scaled_w(4), margin_top=self._scaled_h(2))

        self.resume_btn = Gtk.Button()
        rl = Gtk.Label()
        rl.set_markup(
            f'<span size="large" weight="bold" color="{GREEN}">'
            f'▶  Resume Print</span>')
        self.resume_btn.add(rl)
        self.resume_btn.set_size_request(self._scaled_w(-1), self._scaled_h(54))
        self.resume_btn.set_sensitive(False)
        self.resume_btn.connect("clicked", self._on_resume)
        self._apply_css(self.resume_btn, CSS_PRIMARY_BTN)
        bar.pack_start(self.resume_btn, True, True, 0)

        self.reset_btn = Gtk.Button()
        cl = Gtk.Label()
        cl.set_markup(
            f'<span size="medium" weight="bold" color="{ERROR}">'
            f'✕  Clear data</span>')
        self.reset_btn.add(cl)
        # Match resume button height — 60 was 6 px taller than Resume's 54,
        # which caused the action row to overshoot the LCD's bottom edge on
        # 800×480 panels (.215, .126). Equal heights + reduced thumb size
        # bring the whole action row inside the safe area.
        self.reset_btn.set_size_request(self._scaled_w(-1), self._scaled_h(54))
        self.reset_btn.set_sensitive(False)
        self.reset_btn.connect("clicked", self._on_reset)
        self._apply_css(self.reset_btn, CSS_DANGER_BTN)
        bar.pack_start(self.reset_btn, True, True, 0)
        return bar

    # =========================================================
    # ACTIONS
    # =========================================================
    def _on_resume(self, w):
        # Fire the resume immediately, then navigate to job_status so
        # the operator sees the heating progress / live print state
        # instead of staying on this panel (which would look "stuck"
        # while the heaters ramp up before any motion happens).
        try:
            self._screen._ws.klippy.gcode_script("PLR_RESUME_PRINT")
        except Exception as e:
            logging.exception("PLR_RESUME_PRINT failed: %s", e)
            self._screen.show_popup_message(
                _("Failed to resume: %s") % e)
            return
        # Disable the buttons so a double-tap during transition can't
        # fire PLR_RESUME_PRINT twice.
        try:
            self.resume_btn.set_sensitive(False)
            self.reset_btn.set_sensitive(False)
        except Exception:
            pass
        # Navigate to the print panel. job_status is KS's standard
        # in-print panel (themed in our build); fall back through
        # qalam_print → main if for some reason it can't load.
        try:
            self._screen.show_panel("job_status", _("Printing"))
        except Exception:
            try:
                self._screen.show_panel("qalam_print", _("Printing"))
            except Exception:
                logging.exception(
                    "navigate-to-print after resume failed; "
                    "operator stays on Resume panel")

    def _on_reset(self, w):
        # Wrap in a confirm dialog — clearing a recoverable print is
        # destructive (you can't get it back).
        self._screen._confirm_send_action(
            None,
            _("Clear the recovery data? "
              "This cannot be undone — the saved print will be lost."),
            "printer.gcode.script",
            {"script": "RESET_PLR_FULL"},
        )

    # =========================================================
    # LIVE UPDATES
    # =========================================================
    def activate(self):
        if self.update_timer is None:
            # 1-Hz refresh is enough; tick is a single localhost HTTP call.
            self.update_timer = GLib.timeout_add_seconds(1, self._tick)
        self._refresh()

    def deactivate(self):
        if self.update_timer is not None:
            GLib.source_remove(self.update_timer)
            self.update_timer = None

    def _tick(self):
        self._refresh()
        return True

    # =========================================================
    # MOONRAKER POLLING — bypasses KS's static subscription cache.
    # =========================================================
    def _query_plr(self):
        """Fetch printer.power_loss_recovery directly from moonraker.
        KS's `_printer.get_stat()` returns whatever screen.py:ws_subscribe
        cached at startup, which doesn't include the nested
        saved_state dict. So we hit the HTTP endpoint each tick."""
        try:
            url = ("http://127.0.0.1:7125/printer/objects/query"
                   "?power_loss_recovery")
            with _urlreq.urlopen(url, timeout=2) as resp:
                doc = json.loads(resp.read().decode("utf-8"))
            return (doc.get("result", {})
                       .get("status", {})
                       .get("power_loss_recovery", {})) or {}
        except Exception as e:
            logging.debug("PLR query failed: %s", e)
            return {}

    def _query_thumbnails(self, filename):
        """Fetch the gcode metadata's `thumbnails` array from moonraker.
        Returns a list of dicts with width/height/relative_path, or []."""
        try:
            url = ("http://127.0.0.1:7125/server/files/metadata?filename="
                   + _urlparse.quote(filename, safe=""))
            with _urlreq.urlopen(url, timeout=3) as resp:
                doc = json.loads(resp.read().decode("utf-8"))
            return (doc.get("result", {}).get("thumbnails")) or []
        except Exception as e:
            logging.debug("metadata query failed for %r: %s", filename, e)
            return []

    def _load_thumbnail(self, filename):
        """Fetch the largest-available thumbnail for `filename` and load
        it into self.thumb_img. Falls back to a blank image on failure."""
        thumbs = self._query_thumbnails(filename)
        if not thumbs:
            self.thumb_img.clear()
            return
        # Sort by width ascending, take the largest that fits our
        # display target (~280×280 box, so 300×300 is ideal).
        best = sorted(thumbs, key=lambda t: t.get("width", 0))[-1]
        rel = best.get("relative_path") or ""
        if not rel:
            self.thumb_img.clear()
            return
        # Thumbnails live on disk under printer_data/gcodes/.thumbs/.
        # Loading via filesystem is faster and avoids an HTTP roundtrip.
        path = os.path.join(GCODE_ROOT, rel)
        if not os.path.isfile(path):
            self.thumb_img.clear()
            return
        try:
            pix = GdkPixbuf.Pixbuf.new_from_file_at_size(
                path, self._scaled_w(200), self._scaled_h(200))
            self.thumb_img.set_from_pixbuf(pix)
        except Exception as e:
            logging.debug("thumbnail load failed for %s: %s", path, e)
            self.thumb_img.clear()

    # =========================================================
    # REFRESH — rebuilds badge + filename + thumbnail + button state
    # =========================================================
    def _refresh(self):
        plr = self._query_plr()
        ss = plr.get("saved_state") or {}

        filename = (ss.get("current_file")
                    or plr.get("filename")  # legacy fallback
                    or plr.get("file")
                    or "")
        avail = bool(filename)

        # ---- badge ----
        if avail:
            self.badge_lbl.set_markup(
                f'<span size="x-large" weight="bold" color="{GREEN}">'
                f'●  Recovery available</span>')
            self._apply_css(self.badge_box, CSS_BADGE_AVAIL)
        else:
            self.badge_lbl.set_markup(
                f'<span size="x-large" weight="bold" color="{SUBTEXT}">'
                f'No recovery available</span>')
            self._apply_css(self.badge_box, CSS_BADGE_NONE)

        # ---- filename label ----
        display_name = filename or "—"
        # Strip any subdir prefix for display (path/to/foo.gcode → foo.gcode)
        display_name = display_name.replace("\\", "/").rsplit("/", 1)[-1]
        self.file_lbl.set_markup(
            f'<span size="large" weight="bold" color="{WHITE}">'
            f'{GLib.markup_escape_text(display_name)}</span>')

        # ---- thumbnail (only refetch when filename changes) ----
        if avail and filename != self._last_filename:
            self._load_thumbnail(filename)
            self._last_filename = filename
        elif not avail:
            self.thumb_img.clear()
            self._last_filename = None

        # ---- buttons ----
        self.resume_btn.set_sensitive(
            avail and self._printer.state in
            ("ready", "idle", "standby", "error"))
        self.reset_btn.set_sensitive(avail)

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
