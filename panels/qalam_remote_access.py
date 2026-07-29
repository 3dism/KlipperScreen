"""
3DISM QALAM - Remote Access Panel
Bambu-lab inspired, green-on-black, clean cards.

Replaces the default 'remote_access' panel. Same pairing flow as the
original — POST {serial, tunnel_id} to https://3dismcloud.com/api/pairing
and display the returned 6-char code, polling /api/pairing/status until
the user enters it on 3dismcloud.com/pair.

Pages (single-panel stack):
  - status:  shows whether we're paired (badge + facts grid)
  - code:    shows the pairing code with a countdown + waiting status
  - error:   network/server errors with a retry
Copyright (C) 2026  3DISM
"""

import json
import logging
import os
import re
import socket
import subprocess
import threading
import urllib.error
import urllib.request

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib, Pango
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

CSS_BADGE_OK = (
    f"box {{"
    f"  background: {CARD_BG};"
    f"  border: 2px solid {GREEN};"
    f"  border-radius: 14px;"
    f"  padding: 14px 24px;"
    f"}}"
)

CSS_BADGE_OFF = (
    f"box {{"
    f"  background: {CARD_BG};"
    f"  border: 1px solid {CARD_BORDER};"
    f"  border-radius: 14px;"
    f"  padding: 14px 24px;"
    f"}}"
)

CSS_INFO_CARD = (
    f"box {{"
    f"  background: {CARD_BG};"
    f"  border: 1px solid {CARD_BORDER};"
    f"  border-radius: 10px;"
    f"  padding: 8px 12px;"
    f"}}"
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

CSS_CODE_CARD = (
    f"box {{"
    f"  background: {CARD_BG};"
    f"  border: 2px solid {GREEN};"
    f"  border-radius: 16px;"
    f"  padding: 24px 36px;"
    f"}}"
)

DEVICE_INFO_PATH = "/etc/klipper-remote/device-info.json"
CLOUD_API        = "https://3dismcloud.com"
CLOUD_DOMAIN     = "3dismcloud.com"
CLOUD_PAIR_URL   = "3dismcloud.com/pair"
CONFIG_DIR       = "/etc/klipper-remote"
FRPC_TOML        = "/etc/klipper-remote/frpc.toml"
REMOTE_SERVICE   = "klipper-remote"
PRINTER_DATA_DIRS = ("/home/qalam", "/home/biqu", "/home/pi", "/home/mks")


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
        title = title or _("Remote Access")
        super().__init__(screen, title)

        self._device     = self._load_device_info()
        self._timer_id   = None
        self._check_id   = None
        self._remaining  = 0

        # Stack lets us swap between the status view and the pairing-
        # code view in-place without changing panels.
        self._stack = Gtk.Stack()
        self._stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self._stack.set_transition_duration(180)
        self._stack.set_hexpand(True)
        self._stack.set_vexpand(True)
        self._stack.add_named(self._page_status(),  "status")
        self._stack.add_named(self._page_code(),    "code")
        self._stack.add_named(self._page_loading(), "loading")
        self._stack.add_named(self._page_error(),   "error")
        self._stack.set_visible_child_name("status")

        self.content.add(self._stack)

    # =========================================================
    # PAGE: status (default)
    # =========================================================
    def _page_status(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8,
                      margin_start=self._scaled_w(8), margin_end=self._scaled_w(8),
                      margin_top=self._scaled_h(6), margin_bottom=self._scaled_h(6),
                      hexpand=True, vexpand=True)

        # Badge
        badge_wrap = Gtk.Box(halign=Gtk.Align.CENTER)
        self._badge_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                                  spacing=4, halign=Gtk.Align.CENTER)
        self._badge_lbl = Gtk.Label()
        self._badge_lbl.set_markup(
            f'<span size="x-large" weight="bold" color="{SUBTEXT}">'
            f'Checking…</span>')
        self._badge_lbl.set_halign(Gtk.Align.CENTER)
        self._badge_box.pack_start(self._badge_lbl, False, False, 0)
        self._apply_css(self._badge_box, CSS_BADGE_OFF)
        badge_wrap.pack_start(self._badge_box, True, False, 0)
        box.pack_start(badge_wrap, False, False, 0)

        # Facts grid
        grid = Gtk.Grid(row_homogeneous=True, column_homogeneous=True,
                        row_spacing=6, column_spacing=6,
                        hexpand=True, vexpand=True)
        self._fact_lbls = {}
        items = [
            ("serial",    "Device serial"),
            ("tunnel",    "Tunnel ID"),
            ("cloud",     "Cloud URL"),
            ("local_ip",  "Local IP"),
        ]
        for idx, (key, label) in enumerate(items):
            col = idx % 2
            row = idx // 2
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4,
                           hexpand=True, vexpand=True)
            self._apply_css(card, CSS_INFO_CARD)
            ll = Gtk.Label()
            ll.set_markup(
                f'<span size="small" color="{SUBTEXT}">{label}</span>')
            ll.set_halign(Gtk.Align.START)
            card.pack_start(ll, False, False, 0)
            vv = Gtk.Label()
            vv.set_markup(
                f'<span size="medium" weight="bold" color="{WHITE}">—</span>')
            vv.set_halign(Gtk.Align.START)
            vv.set_ellipsize(Pango.EllipsizeMode.END)
            card.pack_start(vv, True, True, 0)
            self._fact_lbls[key] = vv
            grid.attach(card, col, row, 1, 1)
        box.pack_start(grid, True, True, 0)

        # Pair button (the meaningful action)
        btn_row = Gtk.Box(spacing=8, homogeneous=True,
                          margin_start=self._scaled_w(4), margin_end=self._scaled_w(4))
        pair_btn = Gtk.Button()
        pl = Gtk.Label()
        pl.set_markup(
            f'<span size="x-large" weight="bold" color="{GREEN}">'
            f'⤴  Get pairing code</span>')
        pair_btn.add(pl)
        pair_btn.set_size_request(self._scaled_w(-1), self._scaled_h(58))
        pair_btn.connect("clicked", self._on_get_code)
        self._apply_css(pair_btn, CSS_BTN_PRIMARY)
        btn_row.pack_start(pair_btn, True, True, 0)
        box.pack_start(btn_row, False, False, 0)

        # 3DISM 2026-05-13: shortened hint + single-line (was 2-line wrapped)
        # so the hint stays inside the visible area on 800×480 LCDs. Same
        # information — operator can also see the cloud URL in the facts grid
        # above ("Cloud URL: https://3dismcloud.com").
        hint = Gtk.Label()
        hint.set_markup(
            f'<span size="small" color="{SUBTEXT}">'
            f'Then enter the code at <b>{CLOUD_PAIR_URL}</b>'
            f'</span>')
        hint.set_halign(Gtk.Align.CENTER)
        hint.set_ellipsize(Pango.EllipsizeMode.END)
        hint.set_margin_bottom(self._scaled_h(2))
        box.pack_start(hint, False, False, 0)
        return box

    # =========================================================
    # PAGE: pairing code (with countdown)
    # =========================================================
    def _page_code(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14,
                      halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER,
                      hexpand=True, vexpand=True,
                      margin_top=self._scaled_h(8), margin_bottom=self._scaled_h(8))

        instr = Gtk.Label()
        instr.set_markup(
            f'<span size="medium" color="{SUBTEXT}">'
            f'Open <b>{CLOUD_PAIR_URL}</b> and enter:</span>')
        instr.set_halign(Gtk.Align.CENTER)
        box.pack_start(instr, False, False, 0)

        # Big code card (green outlined)
        code_wrap = Gtk.Box(halign=Gtk.Align.CENTER)
        code_card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                            halign=Gtk.Align.CENTER)
        self._apply_css(code_card, CSS_CODE_CARD)
        self._code_lbl = Gtk.Label()
        self._code_lbl.set_markup(
            f'<span size="65000" weight="bold" color="{GREEN}'
            f'" font_family="monospace">— — —</span>')
        self._code_lbl.set_selectable(True)
        code_card.pack_start(self._code_lbl, False, False, 0)
        code_wrap.pack_start(code_card, True, False, 0)
        box.pack_start(code_wrap, False, False, 0)

        self._countdown_lbl = Gtk.Label()
        self._countdown_lbl.set_markup(
            f'<span size="medium" color="{SUBTEXT}">Expires in 10:00</span>')
        self._countdown_lbl.set_halign(Gtk.Align.CENTER)
        box.pack_start(self._countdown_lbl, False, False, 0)

        self._wait_status_lbl = Gtk.Label()
        self._wait_status_lbl.set_markup(
            f'<span size="medium" color="{WARN}">'
            f'⟳ waiting for pairing…</span>')
        self._wait_status_lbl.set_halign(Gtk.Align.CENTER)
        box.pack_start(self._wait_status_lbl, False, False, 0)

        # Action row: Refresh code + Cancel
        ar = Gtk.Box(spacing=8, homogeneous=True,
                     margin_top=self._scaled_h(8), margin_start=self._scaled_w(4), margin_end=self._scaled_w(4))
        refresh = Gtk.Button()
        rl = Gtk.Label()
        rl.set_markup(
            f'<span size="medium" weight="bold" color="{GREEN}">'
            f'⟳  New code</span>')
        refresh.add(rl)
        refresh.set_size_request(self._scaled_w(-1), self._scaled_h(60))
        refresh.connect("clicked", self._on_get_code)
        self._apply_css(refresh, CSS_BTN_PRIMARY)
        ar.pack_start(refresh, True, True, 0)

        back = Gtk.Button()
        bl = Gtk.Label()
        bl.set_markup(
            f'<span size="medium" weight="bold" color="{WHITE}">'
            f'Cancel</span>')
        back.add(bl)
        back.set_size_request(self._scaled_w(-1), self._scaled_h(60))
        back.connect("clicked", lambda *_: (self._cancel_timers(),
                                            self._stack.set_visible_child_name("status")))
        self._apply_css(back, CSS_BTN_NEUTRAL)
        ar.pack_start(back, True, True, 0)
        box.pack_start(ar, False, False, 0)
        return box

    def _page_loading(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16,
                      halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER,
                      hexpand=True, vexpand=True)
        spinner = Gtk.Spinner()
        spinner.set_size_request(self._scaled_w(64), self._scaled_h(64))
        spinner.start()
        box.pack_start(spinner, False, False, 0)
        lbl = Gtk.Label()
        lbl.set_markup(
            f'<span size="medium" color="{SUBTEXT}">'
            f'Contacting 3DISM Cloud…</span>')
        box.pack_start(lbl, False, False, 0)
        return box

    def _page_error(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                      halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER,
                      hexpand=True, vexpand=True,
                      margin_start=self._scaled_w(20), margin_end=self._scaled_w(20))
        head = Gtk.Label()
        head.set_markup(
            f'<span size="x-large" weight="bold" color="{ERROR}">'
            f'⚠  Error</span>')
        box.pack_start(head, False, False, 0)
        self._error_lbl = Gtk.Label()
        self._error_lbl.set_markup(
            f'<span size="medium" color="{WHITE}">Unknown error</span>')
        self._error_lbl.set_justify(Gtk.Justification.CENTER)
        self._error_lbl.set_line_wrap(True)
        self._error_lbl.set_max_width_chars(48)
        box.pack_start(self._error_lbl, False, False, 0)

        ar = Gtk.Box(spacing=8, homogeneous=True, margin_top=self._scaled_h(8))
        retry = Gtk.Button()
        rl = Gtk.Label()
        rl.set_markup(
            f'<span size="medium" weight="bold" color="{GREEN}">'
            f'Retry</span>')
        retry.add(rl)
        retry.set_size_request(self._scaled_w(-1), self._scaled_h(60))
        retry.connect("clicked", self._on_get_code)
        self._apply_css(retry, CSS_BTN_PRIMARY)
        ar.pack_start(retry, True, True, 0)

        back = Gtk.Button()
        bl = Gtk.Label()
        bl.set_markup(
            f'<span size="medium" weight="bold" color="{WHITE}">Back</span>')
        back.add(bl)
        back.set_size_request(self._scaled_w(-1), self._scaled_h(60))
        back.connect("clicked",
                     lambda *_: self._stack.set_visible_child_name("status"))
        self._apply_css(back, CSS_BTN_NEUTRAL)
        ar.pack_start(back, True, True, 0)
        box.pack_start(ar, False, False, 0)
        return box

    # =========================================================
    # ACTIONS — pairing flow
    # =========================================================
    def _on_get_code(self, *_):
        self._cancel_timers()
        self._stack.set_visible_child_name("loading")
        threading.Thread(target=self._request_code, daemon=True).start()

    def _request_code(self):
        info = self._device or self._load_device_info()
        serial    = (info or {}).get("serial", "") \
                    or self._read_text("/etc/machine-serial")
        tunnel_id = (info or {}).get("tunnel_id", "")

        if not serial or not tunnel_id:
            GLib.idle_add(
                self._set_error,
                "Device info missing.\n"
                "Run the 3DISM cloud installer first.")
            return

        # A pairing code is only useful if we can also persist what comes
        # back WITH it (see _persist_pairing_material). KlipperScreen runs
        # as root on the 3DISM image; if it somehow does not, fail loudly
        # rather than mint a code that strands the machine on a stale
        # tunnel_id.
        if not os.access(CONFIG_DIR, os.W_OK):
            GLib.idle_add(
                self._set_error,
                "Cannot write %s.\n"
                "Re-run the 3DISM cloud installer as root." % CONFIG_DIR)
            return

        try:
            payload = json.dumps(
                {"serial": serial, "tunnel_id": tunnel_id}).encode()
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
            self._persist_pairing_material(data, serial, tunnel_id)
            GLib.idle_add(self._show_code, code, expires_in)
        except urllib.error.URLError as e:
            reason = str(getattr(e, "reason", e))
            GLib.idle_add(
                self._set_error,
                f"Cannot reach 3DISM Cloud.\nCheck WiFi.\n{reason}")
        except Exception as e:
            GLib.idle_add(self._set_error, str(e))

    def _persist_pairing_material(self, data, serial, cur_tunnel_id):
        """Apply everything /api/pairing/request returns — not just the code.

        The server mints a FRESH api_key + notify_token on every request, and
        for a machine it has never registered it allocates a brand-new random
        tunnel_id. Until 2026-07-29 this panel kept only `code` and discarded
        the rest, so once the customer paired:
          * frpc still served the OLD subdomain  -> the paired URL 404'd
          * /etc/klipper-remote/api_key was stale -> heartbeat auth failed
        (Hit in the field on QLM-3003 — the machines row and frpc disagreed.)
        This mirrors what cloud-server/installer/install.sh does.

        Returns the tunnel_id now in effect. Never raises: a failure here must
        not swallow an otherwise-valid code, it is logged instead.
        """
        assigned = (data.get("assigned_tunnel_id") or "").strip()
        api_key = (data.get("api_key") or "").strip()
        notify = (data.get("notify_token") or "").strip()

        def _write(path, text, mode):
            with open(path, "w") as fh:
                fh.write(text)
            os.chmod(path, mode)

        try:
            # Secrets are STAGED, not applied. The server keeps the new
            # hashes on the pairing_codes row and only promotes them onto
            # the machines row when the code is actually claimed, so
            # writing them live here would break the heartbeat of an
            # already-paired machine whose user pressed this button and
            # then never finished a new pairing. _on_paired() promotes.
            self._pending_serial = serial
            if api_key:
                _write("%s/api_key.pending" % CONFIG_DIR, api_key, 0o600)
            if notify:
                _write("%s/notify_token.pending" % CONFIG_DIR,
                       notify, 0o600)
            if not assigned:
                return cur_tunnel_id
            _write("%s/assigned_tunnel_id" % CONFIG_DIR, assigned + "\n", 0o644)
            if assigned == cur_tunnel_id:
                return cur_tunnel_id

            # tunnel_id changed -> frpc must advertise the NEW subdomain, else
            # the URL the customer gets after pairing resolves to nothing.
            with open(FRPC_TOML) as fh:
                toml = fh.read()
            toml = re.sub(r"(?m)^(name\s*=\s*).*$",
                          '\\1"%s-web"' % assigned, toml)
            toml = re.sub(r"(?m)^(subdomain\s*=\s*).*$",
                          '\\1"%s"' % assigned, toml)
            _write(FRPC_TOML, toml, 0o600)
            _write("%s/tunnel_id" % CONFIG_DIR, assigned + "\n", 0o644)

            info = dict(self._load_device_info() or {})
            info.update({
                "serial": serial,
                "tunnel_id": assigned,
                "server": CLOUD_DOMAIN,
                "url": "https://%s.%s" % (assigned, CLOUD_DOMAIN),
            })
            _write(DEVICE_INFO_PATH, json.dumps(info, indent=2), 0o644)
            self._device = info

            subprocess.run(["systemctl", "restart", REMOTE_SERVICE],
                           timeout=45, check=False)
            logging.info("remote_access: tunnel_id %s -> %s (frpc restarted)",
                         cur_tunnel_id or "?", assigned)
            return assigned
        except Exception as e:
            logging.error(
                "remote_access: could not apply pairing material: %s", e)
            return cur_tunnel_id

    def _promote_pending_secrets(self):
        """Move the staged pairing secrets into place once the code is claimed.

        Called from _on_paired(). Before the claim the machines row still
        authenticates with the PREVIOUS api_key, which is why these are staged
        rather than written straight out by _persist_pairing_material().
        """
        serial = (getattr(self, "_pending_serial", "")
                  or (self._device or {}).get("serial", ""))
        try:
            for name in ("api_key", "notify_token"):
                pending = "%s/%s.pending" % (CONFIG_DIR, name)
                live = "%s/%s" % (CONFIG_DIR, name)
                if os.path.exists(pending):
                    os.replace(pending, live)
                    os.chmod(live, 0o600)
            notify_path = "%s/notify_token" % CONFIG_DIR
            if serial and os.path.exists(notify_path):
                with open(notify_path) as fh:
                    self._write_moonraker_secrets(serial, fh.read().strip())
            logging.info("remote_access: pairing secrets promoted for %s",
                         serial or "?")
        except Exception as e:
            logging.error(
                "remote_access: could not promote pairing secrets: %s", e)

    @staticmethod
    def _write_moonraker_secrets(serial, notify_token):
        """Keep the Moonraker webhook token in step with the notify_token.

        Print-event emails authenticate per-machine; a stale token here means
        the cloud silently drops this printer's notifications.
        """
        try:
            import pwd
            for home in PRINTER_DATA_DIRS:
                pdata = "%s/printer_data" % home
                if not os.path.isdir(pdata):
                    continue
                path = "%s/moonraker.secrets" % pdata
                with open(path, "w") as fh:
                    fh.write("[machine]\nserial = %s\n\n"
                             "[webhook]\ntoken = %s\n" % (serial, notify_token))
                os.chmod(path, 0o600)
                try:
                    st = os.stat(home)
                    os.chown(path, st.st_uid, st.st_gid)
                except Exception:
                    pass
                return
        except Exception as e:
            logging.warning("remote_access: moonraker.secrets not updated: %s", e)

    def _show_code(self, code, expires_in):
        # Format the code with a separating space if it's 6+ chars
        # so it's easier to read off the screen.
        nice = code
        if len(code) >= 6 and "-" not in code and " " not in code:
            half = len(code) // 2
            nice = code[:half] + " " + code[half:]
        self._code_lbl.set_markup(
            f'<span size="65000" weight="bold" color="{GREEN}"'
            f' font_family="monospace">{nice}</span>')
        self._wait_status_lbl.set_markup(
            f'<span size="medium" color="{WARN}">'
            f'⟳ waiting for pairing…</span>')
        self._remaining = expires_in
        self._update_countdown()
        self._stack.set_visible_child_name("code")

        # Tick countdown each second + poll for "paired" every 8 s
        self._timer_id = GLib.timeout_add(1000, self._tick_countdown)
        self._check_id = GLib.timeout_add(8000, self._check_paired)
        return False

    def _tick_countdown(self):
        self._remaining -= 1
        self._update_countdown()
        if self._remaining <= 0:
            self._timer_id = None
            self._stack.set_visible_child_name("status")
            return False
        return True

    def _update_countdown(self):
        m = self._remaining // 60
        s = self._remaining % 60
        self._countdown_lbl.set_markup(
            f'<span size="medium" color="{SUBTEXT}">'
            f'Expires in {m:02d}:{s:02d}</span>')

    def _check_paired(self):
        info = self._device or self._load_device_info()
        serial = (info or {}).get("serial", "") \
                  or self._read_text("/etc/machine-serial")
        if not serial:
            return False
        threading.Thread(target=self._do_check_paired,
                         args=(serial,), daemon=True).start()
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
                GLib.idle_add(self._on_paired)
        except Exception as e:
            logging.debug("pairing status check failed: %s", e)

    def _on_paired(self):
        self._cancel_timers()
        self._wait_status_lbl.set_markup(
            f'<span size="medium" weight="bold" color="{GREEN}">'
            f'✓  Paired!</span>')
        # Update local device-info if we can, then return to status
        try:
            info = self._load_device_info()
            info["paired"] = True
            with open(DEVICE_INFO_PATH, "w") as f:
                json.dump(info, f)
            self._device = info
        except Exception:
            pass
        self._promote_pending_secrets()
        # Give the user 2 s to see the success state, then back to status
        GLib.timeout_add_seconds(2, self._after_pair_success)
        return False

    def _after_pair_success(self):
        self._stack.set_visible_child_name("status")
        self._refresh_status()
        return False

    def _set_error(self, msg):
        self._error_lbl.set_markup(
            f'<span size="medium" color="{WHITE}">'
            f'{GLib.markup_escape_text(msg)}</span>')
        self._stack.set_visible_child_name("error")
        return False

    def _cancel_timers(self):
        if self._timer_id is not None:
            GLib.source_remove(self._timer_id)
            self._timer_id = None
        if self._check_id is not None:
            GLib.source_remove(self._check_id)
            self._check_id = None

    # =========================================================
    # STATUS REFRESH (the default page)
    # =========================================================
    def activate(self):
        # Refresh status when the panel becomes visible
        self._refresh_status()

    def deactivate(self):
        self._cancel_timers()

    def _refresh_status(self):
        info = self._load_device_info()
        configured = bool(info)
        paired = configured and bool(info.get("paired"))
        if paired:
            self._badge_lbl.set_markup(
                f'<span size="x-large" weight="bold" color="{GREEN}">'
                f'●  Paired with 3DISM Cloud</span>')
            self._apply_css(self._badge_box, CSS_BADGE_OK)
        elif configured:
            self._badge_lbl.set_markup(
                f'<span size="x-large" weight="bold" color="{WARN}">'
                f'○  Configured · not paired yet</span>')
            self._apply_css(self._badge_box, CSS_BADGE_OFF)
        else:
            self._badge_lbl.set_markup(
                f'<span size="x-large" weight="bold" color="{SUBTEXT}">'
                f'○  Remote access not configured</span>')
            self._apply_css(self._badge_box, CSS_BADGE_OFF)

        self._set_fact("serial",
                       (info or {}).get("serial")
                       or self._read_text("/etc/machine-serial"))
        self._set_fact("tunnel",   (info or {}).get("tunnel_id") or "—")
        self._set_fact("cloud",    CLOUD_API)
        self._set_fact("local_ip", self._local_ip())

    def _set_fact(self, key, value):
        lbl = self._fact_lbls.get(key)
        if lbl is None:
            return
        lbl.set_markup(
            f'<span size="medium" weight="bold" color="{WHITE}">'
            f'{GLib.markup_escape_text(str(value))}</span>')

    # =========================================================
    # HELPERS
    # =========================================================
    @staticmethod
    def _load_device_info():
        try:
            with open(DEVICE_INFO_PATH) as f:
                return json.load(f)
        except Exception:
            return {}

    @staticmethod
    def _read_text(path, default="—"):
        try:
            with open(path) as f:
                return f.read().strip() or default
        except Exception:
            return default

    @staticmethod
    def _local_ip():
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(0.5)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            return ip
        except Exception:
            return "—"

    @staticmethod
    def _apply_css(widget, css_str):
        try:
            p = Gtk.CssProvider()
            p.load_from_data(css_str.encode())
            widget.get_style_context().add_provider(
                p, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        except Exception:
            pass
