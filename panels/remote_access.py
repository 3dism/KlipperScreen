"""
3DISM Cloud — Remote Access Panel for KlipperScreen
====================================================
Allows pairing this printer with 3DISM Cloud for remote access.

Place this file in: ~/KlipperScreen/panels/remote_access.py

Add to KlipperScreen.conf:
  [menu __main remote_access]
  name: Remote Access
  icon: network
  panel: remote_access
"""

import json
import logging
import threading
import urllib.request
import urllib.error

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib

from ks_includes.screen_panel import ScreenPanel

logger = logging.getLogger("klipperscreen")

DEVICE_INFO_PATH = "/etc/klipper-remote/device-info.json"
CLOUD_API        = "https://3dismcloud.com"
CLOUD_DOMAIN     = "3dismcloud.com"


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
        self._device    = self._load_device_info()
        self._timer_id  = None
        self._check_id  = None
        self._bound_id  = None
        self._remaining = 0
        self._build_ui()

    # ── Device Info ───────────────────────────────────────────

    def _load_device_info(self):
        try:
            with open(DEVICE_INFO_PATH) as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"[3DISM] Could not read device info: {e}")
            return {}

    # ── UI ────────────────────────────────────────────────────

    def _build_ui(self):
        self._stack = Gtk.Stack()
        self._stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self._stack.set_transition_duration(150)
        self._stack.set_hexpand(True)
        self._stack.set_vexpand(True)

        self._stack.add_named(self._page_ready(),   "ready")
        self._stack.add_named(self._page_loading(), "loading")
        self._stack.add_named(self._page_code(),    "code")
        self._stack.add_named(self._page_success(), "success")
        self._stack.add_named(self._page_error(),   "error")

        if not self._device:
            self._set_error("Device not configured.\nRun the installer first.")
            self._stack.set_visible_child_name("error")
        else:
            self._stack.set_visible_child_name("ready")

        self.content.add(self._stack)
        self.content.show_all()

    # ── Pages ─────────────────────────────────────────────────

    def _page_ready(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
        box.set_valign(Gtk.Align.CENTER)
        box.set_halign(Gtk.Align.CENTER)
        box.set_margin_top(20)

        tunnel_id = self._device.get("tunnel_id", "unknown") if self._device else "unknown"

        id_lbl = Gtk.Label()
        id_lbl.set_markup(
            f'<span size="small" color="#aaaaaa">Machine ID</span>\n'
            f'<span size="large" weight="bold">{tunnel_id}</span>'
        )
        id_lbl.set_justify(Gtk.Justification.CENTER)
        box.pack_start(id_lbl, False, False, 0)

        desc = Gtk.Label(label="Tap the button to get a pairing code,\nthen enter it at 3dismcloud.com/pair")
        desc.set_justify(Gtk.Justification.CENTER)
        desc.set_line_wrap(True)
        box.pack_start(desc, False, False, 0)

        btn = Gtk.Button(label="Get Pairing Code")
        btn.set_size_request(self._scaled_w(250), self._scaled_h(60))
        btn.connect("clicked", self._on_get_code)
        box.pack_start(btn, False, False, 0)

        return box

    def _page_loading(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        box.set_valign(Gtk.Align.CENTER)
        box.set_halign(Gtk.Align.CENTER)

        spinner = Gtk.Spinner()
        spinner.set_size_request(self._scaled_w(52), self._scaled_h(52))
        spinner.start()
        box.pack_start(spinner, False, False, 0)

        box.pack_start(Gtk.Label(label="Contacting 3DISM Cloud..."), False, False, 0)
        return box

    def _page_code(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        box.set_valign(Gtk.Align.CENTER)
        box.set_halign(Gtk.Align.CENTER)
        box.set_margin_top(10)

        box.pack_start(
            Gtk.Label(label="Go to 3dismcloud.com/pair and enter:"),
            False, False, 0
        )

        self._code_lbl = Gtk.Label()
        self._code_lbl.set_markup('<span size="xx-large" weight="bold" color="#4CAF50">--- ---</span>')
        box.pack_start(self._code_lbl, False, False, 0)

        self._countdown_lbl = Gtk.Label(label="Expires in: 10:00")
        box.pack_start(self._countdown_lbl, False, False, 0)

        self._status_lbl = Gtk.Label(label="Waiting for pairing...")
        box.pack_start(self._status_lbl, False, False, 0)

        btn = Gtk.Button(label="Get New Code")
        btn.set_size_request(self._scaled_w(200), self._scaled_h(50))
        btn.connect("clicked", self._on_get_code)
        box.pack_start(btn, False, False, 0)

        return box

    def _page_success(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        box.set_valign(Gtk.Align.CENTER)
        box.set_halign(Gtk.Align.CENTER)

        ok_lbl = Gtk.Label()
        ok_lbl.set_markup('<span size="xx-large" weight="bold" color="#4CAF50">✓  Paired!</span>')
        box.pack_start(ok_lbl, False, False, 0)

        self._url_lbl = Gtk.Label()
        self._url_lbl.set_markup('<span size="medium" color="#2196F3">http://...</span>')
        self._url_lbl.set_selectable(True)
        box.pack_start(self._url_lbl, False, False, 0)

        desc = Gtk.Label(label="This printer is now accessible remotely from anywhere.")
        desc.set_justify(Gtk.Justification.CENTER)
        desc.set_line_wrap(True)
        box.pack_start(desc, False, False, 0)

        btn = Gtk.Button(label="Re-Pair")
        btn.set_size_request(self._scaled_w(160), self._scaled_h(50))
        btn.connect("clicked", self._on_get_code)
        box.pack_start(btn, False, False, 10)

        return box

    def _page_error(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        box.set_valign(Gtk.Align.CENTER)
        box.set_halign(Gtk.Align.CENTER)

        err_icon = Gtk.Label()
        err_icon.set_markup('<span size="x-large" color="#F44336">⚠  Error</span>')
        box.pack_start(err_icon, False, False, 0)

        self._error_lbl = Gtk.Label(label="Unknown error")
        self._error_lbl.set_justify(Gtk.Justification.CENTER)
        self._error_lbl.set_line_wrap(True)
        self._error_lbl.set_max_width_chars(32)
        box.pack_start(self._error_lbl, False, False, 0)

        btn = Gtk.Button(label="Retry")
        btn.set_size_request(self._scaled_w(160), self._scaled_h(50))
        btn.connect("clicked", self._on_get_code)
        box.pack_start(btn, False, False, 0)

        return box

    # ── Helpers ───────────────────────────────────────────────

    def _set_error(self, msg):
        self._error_lbl.set_text(msg)

    def _go(self, page):
        self._stack.set_visible_child_name(page)
        self._stack.show_all()
        return False  # for GLib.idle_add

    # ── Actions ───────────────────────────────────────────────

    def _on_get_code(self, _widget):
        self._cancel_timers()
        self._stack.set_visible_child_name("loading")
        threading.Thread(target=self._request_code, daemon=True).start()

    def _request_code(self):
        serial    = self._device.get("serial", "")
        tunnel_id = self._device.get("tunnel_id", "")

        if not serial or not tunnel_id:
            GLib.idle_add(self._set_error, "Device info missing.\nRe-run the installer.")
            GLib.idle_add(self._go, "error")
            return

        try:
            payload = json.dumps({"serial": serial, "tunnel_id": tunnel_id}).encode()
            req = urllib.request.Request(
                f"{CLOUD_API}/api/pairing/request",
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read())

            code       = data.get("code", "")
            expires_in = int(data.get("expires_in", 600))

            if not code:
                raise ValueError("Server returned empty code")

            GLib.idle_add(self._show_code, code, expires_in)

        except urllib.error.URLError as e:
            reason = str(getattr(e, 'reason', e))
            GLib.idle_add(self._set_error, f"Cannot reach server.\nCheck WiFi.\n{reason}")
            GLib.idle_add(self._go, "error")
        except Exception as e:
            GLib.idle_add(self._set_error, str(e))
            GLib.idle_add(self._go, "error")

    def _show_code(self, code, expires_in):
        self._code_lbl.set_markup(
            f'<span size="xx-large" weight="bold" color="#4CAF50">{code}</span>'
        )
        self._status_lbl.set_text("Waiting for pairing...")
        self._remaining = expires_in
        self._update_countdown()
        self._go("code")

        self._timer_id = GLib.timeout_add(1000, self._tick)
        self._check_id = GLib.timeout_add(8000, self._check_paired)
        return False

    def _tick(self):
        self._remaining -= 1
        self._update_countdown()
        if self._remaining <= 0:
            self._timer_id = None
            GLib.idle_add(self._go, "ready")
            return False
        return True

    def _update_countdown(self):
        mins = self._remaining // 60
        secs = self._remaining % 60
        self._countdown_lbl.set_text(f"Expires in: {mins:02d}:{secs:02d}")

    def _check_paired(self):
        serial = self._device.get("serial", "")
        if serial:
            threading.Thread(target=self._do_check_paired, args=(serial,), daemon=True).start()
        return True

    def _do_check_paired(self, serial):
        try:
            payload = json.dumps({"serial": serial}).encode()
            req = urllib.request.Request(
                f"{CLOUD_API}/api/pairing/status",
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read())

            if data.get("paired"):
                tunnel_id = self._device.get("tunnel_id", "")
                url = f"https://{tunnel_id}.{CLOUD_DOMAIN}"
                GLib.idle_add(self._show_success, url)

        except Exception as e:
            logger.debug(f"[3DISM] Pairing check error: {e}")

    def _show_success(self, url):
        self._url_lbl.set_markup(f'<span size="medium" color="#2196F3">{url}</span>')
        self._cancel_timers()
        self._go("success")
        # Poll every 30s — if user unbinds from the website, go back to ready
        self._bound_id = GLib.timeout_add(30000, self._check_still_bound)
        return False

    def _check_still_bound(self):
        serial = self._device.get("serial", "")
        if serial:
            threading.Thread(target=self._do_check_bound, args=(serial,), daemon=True).start()
        return True

    def _do_check_bound(self, serial):
        try:
            payload = json.dumps({"serial": serial}).encode()
            req = urllib.request.Request(
                f"{CLOUD_API}/api/machine/bound",
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read())
            if data.get("bound"):
                tunnel_id = self._device.get("tunnel_id", "")
                url = f"https://{tunnel_id}.{CLOUD_DOMAIN}"
                GLib.idle_add(self._show_success, url)
            else:
                GLib.idle_add(self._on_unbound)
        except Exception as e:
            logger.debug(f"[3DISM] Bound check error: {e}")

    def _on_unbound(self):
        self._cancel_timers()
        self._go("ready")
        return False

    # ── Timers ────────────────────────────────────────────────

    def _cancel_timers(self):
        if self._timer_id is not None:
            GLib.source_remove(self._timer_id)
            self._timer_id = None
        if self._check_id is not None:
            GLib.source_remove(self._check_id)
            self._check_id = None
        if self._bound_id is not None:
            GLib.source_remove(self._bound_id)
            self._bound_id = None

    # ── Lifecycle ─────────────────────────────────────────────

    def activate(self):
        """Called every time the panel becomes visible — check current bound state."""
        serial = self._device.get("serial", "")
        if serial:
            threading.Thread(target=self._do_check_bound, args=(serial,), daemon=True).start()

    def deactivate(self):
        self._cancel_timers()
