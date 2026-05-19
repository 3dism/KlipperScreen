"""
3DISM Firmware Updater — KlipperScreen Panel
=============================================
Checks for and installs OTA updates from github.com/3dism/printer-firmware

Place this file in: ~/KlipperScreen/panels/firmware_update.py

Add to KlipperScreen.conf:
  [menu __main firmware_update]
  name: Updates
  icon: refresh
  panel: firmware_update
"""

import json
import logging
import os
import subprocess
import threading

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib

from ks_includes.screen_panel import ScreenPanel

logger = logging.getLogger("klipperscreen")

FIRMWARE_VERSION_PATH = "/etc/klipper-remote/firmware-version"
CHECK_FIRMWARE_SCRIPT = "/opt/klipper-remote/check_firmware.sh"
UPDATE_SERVICE        = "klipper-firmware-update"
PROGRESS_FILE         = "/tmp/firmware-update-progress"
UPDATE_FLAG_FILE      = "/tmp/firmware-update-available"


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
        self._poll_id = None
        self._build_ui()

    # ── UI ────────────────────────────────────────────────────

    def _build_ui(self):
        self._stack = Gtk.Stack()
        self._stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self._stack.set_transition_duration(150)
        self._stack.set_hexpand(True)
        self._stack.set_vexpand(True)

        self._stack.add_named(self._page_main(),       "main")
        self._stack.add_named(self._page_checking(),   "checking")
        self._stack.add_named(self._page_available(),  "available")
        self._stack.add_named(self._page_installing(), "installing")
        self._stack.add_named(self._page_result(),     "result")

        self._stack.set_visible_child_name("main")
        self.content.add(self._stack)
        self.content.show_all()

    # ── Pages ─────────────────────────────────────────────────

    def _page_main(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
        box.set_valign(Gtk.Align.CENTER)
        box.set_halign(Gtk.Align.CENTER)
        box.set_margin_top(10)

        title = Gtk.Label()
        title.set_markup('<span size="x-large" weight="bold">Firmware Updates</span>')
        box.pack_start(title, False, False, 0)

        self._version_lbl = Gtk.Label()
        self._version_lbl.set_justify(Gtk.Justification.CENTER)
        box.pack_start(self._version_lbl, False, False, 0)

        self._main_status_lbl = Gtk.Label(label="")
        self._main_status_lbl.set_justify(Gtk.Justification.CENTER)
        self._main_status_lbl.set_line_wrap(True)
        self._main_status_lbl.set_max_width_chars(36)
        box.pack_start(self._main_status_lbl, False, False, 0)

        check_btn = Gtk.Button(label="Check for Updates")
        check_btn.set_size_request(self._scaled_w(240), self._scaled_h(60))
        check_btn.connect("clicked", self._on_check)
        box.pack_start(check_btn, False, False, 0)

        return box

    def _page_checking(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        box.set_valign(Gtk.Align.CENTER)
        box.set_halign(Gtk.Align.CENTER)

        spinner = Gtk.Spinner()
        spinner.set_size_request(self._scaled_w(56), self._scaled_h(56))
        spinner.start()
        box.pack_start(spinner, False, False, 0)

        box.pack_start(Gtk.Label(label="Checking for updates..."), False, False, 0)
        return box

    def _page_available(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        box.set_valign(Gtk.Align.CENTER)
        box.set_halign(Gtk.Align.CENTER)
        box.set_margin_top(10)

        avail_lbl = Gtk.Label()
        avail_lbl.set_markup('<span size="large" weight="bold" color="#4CAF50">Update Available</span>')
        box.pack_start(avail_lbl, False, False, 0)

        self._avail_ver_lbl = Gtk.Label()
        self._avail_ver_lbl.set_justify(Gtk.Justification.CENTER)
        box.pack_start(self._avail_ver_lbl, False, False, 0)

        self._avail_log_lbl = Gtk.Label()
        self._avail_log_lbl.set_justify(Gtk.Justification.CENTER)
        self._avail_log_lbl.set_line_wrap(True)
        self._avail_log_lbl.set_max_width_chars(36)
        box.pack_start(self._avail_log_lbl, False, False, 0)

        install_btn = Gtk.Button(label="Install Update")
        install_btn.set_size_request(self._scaled_w(220), self._scaled_h(60))
        install_btn.connect("clicked", self._on_install)
        box.pack_start(install_btn, False, False, 0)

        back_btn = Gtk.Button(label="Back")
        back_btn.set_size_request(self._scaled_w(120), self._scaled_h(44))
        back_btn.connect("clicked", lambda _: self._go("main"))
        box.pack_start(back_btn, False, False, 0)

        return box

    def _page_installing(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_valign(Gtk.Align.CENTER)
        box.set_halign(Gtk.Align.FILL)
        box.set_margin_start(40)
        box.set_margin_end(40)
        box.set_margin_top(20)

        title = Gtk.Label()
        title.set_markup('<span size="large" weight="bold">Installing Update</span>')
        title.set_halign(Gtk.Align.CENTER)
        box.pack_start(title, False, False, 0)

        # Progress bar
        self._progress_bar = Gtk.ProgressBar()
        self._progress_bar.set_fraction(0.0)
        self._progress_bar.set_show_text(False)
        self._progress_bar.set_size_request(self._scaled_w(-1), self._scaled_h(28))
        box.pack_start(self._progress_bar, False, False, 4)

        # Stage label (main message)
        self._stage_lbl = Gtk.Label(label="Starting...")
        self._stage_lbl.set_halign(Gtk.Align.START)
        self._stage_lbl.set_line_wrap(True)
        self._stage_lbl.set_max_width_chars(44)
        box.pack_start(self._stage_lbl, False, False, 0)

        # Percent label
        self._pct_lbl = Gtk.Label()
        self._pct_lbl.set_markup('<span size="small" color="#aaaaaa">0%</span>')
        self._pct_lbl.set_halign(Gtk.Align.END)
        box.pack_start(self._pct_lbl, False, False, 0)

        note = Gtk.Label()
        note.set_markup('<span size="small" color="#aaaaaa">Do not turn off the printer.</span>')
        note.set_halign(Gtk.Align.CENTER)
        note.set_margin_top(16)
        box.pack_start(note, False, False, 0)

        return box

    def _page_result(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        box.set_valign(Gtk.Align.CENTER)
        box.set_halign(Gtk.Align.CENTER)

        self._result_lbl = Gtk.Label()
        self._result_lbl.set_justify(Gtk.Justification.CENTER)
        self._result_lbl.set_line_wrap(True)
        self._result_lbl.set_max_width_chars(34)
        box.pack_start(self._result_lbl, False, False, 0)

        done_btn = Gtk.Button(label="Done")
        done_btn.set_size_request(self._scaled_w(140), self._scaled_h(54))
        done_btn.connect("clicked", lambda _: self._go("main"))
        box.pack_start(done_btn, False, False, 0)

        return box

    # ── Helpers ───────────────────────────────────────────────

    def _go(self, page):
        self._stack.set_visible_child_name(page)
        self._stack.show_all()
        return False

    def _current_version(self):
        try:
            with open(FIRMWARE_VERSION_PATH) as f:
                return f.read().strip()
        except Exception:
            return "0.0.0"

    def _refresh_version_label(self):
        v = self._current_version()
        self._version_lbl.set_markup(
            f'<span size="small" color="#aaaaaa">Installed version</span>\n'
            f'<span size="medium">{v}</span>'
        )

    # ── Check Actions ─────────────────────────────────────────

    def _on_check(self, _widget):
        self._main_status_lbl.set_text("")
        self._go("checking")
        threading.Thread(target=self._do_check, daemon=True).start()

    def _do_check(self):
        if not os.path.isfile(CHECK_FIRMWARE_SCRIPT):
            GLib.idle_add(self._main_status_lbl.set_text,
                          "Updater not installed.\nRe-run the 3DISM installer.")
            GLib.idle_add(self._go, "main")
            return

        try:
            result = subprocess.run(
                ["bash", CHECK_FIRMWARE_SCRIPT],
                capture_output=True, text=True, timeout=30
            )
            data = json.loads(result.stdout.strip())
        except subprocess.TimeoutExpired:
            GLib.idle_add(self._main_status_lbl.set_text, "Timed out. Check internet and try again.")
            GLib.idle_add(self._go, "main")
            return
        except Exception as e:
            GLib.idle_add(self._main_status_lbl.set_text, f"Error: {e}")
            GLib.idle_add(self._go, "main")
            return

        if data.get("error"):
            GLib.idle_add(self._main_status_lbl.set_text, data["error"])
            GLib.idle_add(self._go, "main")
            return

        if data.get("available"):
            GLib.idle_add(self._show_available,
                          data.get("current", "?"),
                          data.get("latest", "?"),
                          data.get("changelog", ""))
        else:
            GLib.idle_add(self._main_status_lbl.set_markup,
                          f'<span color="#4CAF50">Already up to date  (v{data.get("current","?")})</span>')
            GLib.idle_add(self._go, "main")

    def _show_available(self, current, latest, changelog):
        self._avail_ver_lbl.set_markup(
            f'<span color="#aaaaaa">{current}</span>'
            f'<span>  →  </span>'
            f'<span weight="bold">{latest}</span>'
        )
        short = "\n".join(changelog.replace("\\n", "\n").splitlines()[:3])
        self._avail_log_lbl.set_text(short if short else "No changelog provided.")
        self._go("available")
        return False

    # ── Install Actions ───────────────────────────────────────

    def _on_install(self, _widget):
        # Clear old progress file
        try:
            os.remove(PROGRESS_FILE)
        except Exception:
            pass

        self._update_progress(0.0, "Starting...")
        self._go("installing")
        threading.Thread(target=self._do_install, daemon=True).start()

    def _do_install(self):
        # Reset failed state so service can start again
        subprocess.run(["sudo", "systemctl", "reset-failed", UPDATE_SERVICE],
                       capture_output=True)
        try:
            # --no-block: returns immediately without waiting for the service to finish.
            # This allows the poll loop to run and update the progress bar in real time.
            result = subprocess.run(
                ["sudo", "systemctl", "start", "--no-block", UPDATE_SERVICE],
                capture_output=True, text=True, timeout=10
            )
            if result.returncode != 0:
                err = result.stderr.strip() or "Could not start update service."
                GLib.idle_add(self._show_result, False, err)
                return
        except Exception as e:
            GLib.idle_add(self._show_result, False, str(e))
            return

        # Service is starting — begin polling progress file immediately
        self._poll_id = GLib.timeout_add(500, self._poll_progress)

    def _poll_progress(self):
        # Read progress file
        try:
            with open(PROGRESS_FILE) as f:
                line = f.read().strip()
            if '|' in line:
                frac_str, msg = line.split('|', 1)
                try:
                    frac = float(frac_str)
                    GLib.idle_add(self._update_progress, frac, msg)
                except ValueError:
                    pass
        except Exception:
            pass  # file not written yet

        # Check service state
        try:
            r = subprocess.run(
                ["systemctl", "is-active", UPDATE_SERVICE],
                capture_output=True, text=True, timeout=5
            )
            state = r.stdout.strip()
        except Exception:
            state = "unknown"

        if state == "activating" or state == "active":
            return True  # still running, keep polling

        # Service finished
        self._poll_id = None

        if state == "inactive":
            GLib.idle_add(self._update_progress, 1.0, "Update complete!")
            GLib.idle_add(self._show_result, True, "")
        else:
            # Try to get last progress message as error context
            try:
                with open(PROGRESS_FILE) as f:
                    last = f.read().strip().split('|', 1)[-1]
            except Exception:
                last = ""
            GLib.idle_add(self._show_result, False,
                          f"Failed at: {last}\nCheck journalctl for details." if last
                          else f"Service ended with: {state}")
        return False

    def _update_progress(self, fraction, message):
        self._progress_bar.set_fraction(fraction)
        self._stage_lbl.set_text(message)
        self._pct_lbl.set_markup(
            f'<span size="small" color="#aaaaaa">{int(fraction * 100)}%</span>'
        )
        return False

    def _show_result(self, success, error_msg):
        self._refresh_version_label()
        if success:
            v = self._current_version()
            self._result_lbl.set_markup(
                f'<span size="x-large" weight="bold" color="#4CAF50">Update Complete!</span>\n'
                f'<span size="small" color="#aaaaaa">Version {v} installed.</span>'
            )
        else:
            self._result_lbl.set_markup(
                f'<span size="x-large" weight="bold" color="#F44336">Update Failed</span>\n'
                f'<span size="small">{GLib.markup_escape_text(error_msg)}</span>'
            )
        self._go("result")
        return False

    # ── Lifecycle ─────────────────────────────────────────────

    def activate(self):
        self._refresh_version_label()
        self._main_status_lbl.set_text("")
        self._stack.show_all()
        # If boot-time check already found an update, jump straight to available page
        self._check_flag_file()

    def _check_flag_file(self):
        if not os.path.isfile(UPDATE_FLAG_FILE):
            return
        try:
            with open(UPDATE_FLAG_FILE) as f:
                data = json.loads(f.read().strip())
            if data.get("available"):
                # Already on the updates panel — just go straight to available page
                self._show_available(
                    data.get("current", "?"),
                    data.get("latest", "?"),
                    data.get("changelog", "")
                )
        except Exception:
            pass

    def deactivate(self):
        if self._poll_id is not None:
            GLib.source_remove(self._poll_id)
            self._poll_id = None
