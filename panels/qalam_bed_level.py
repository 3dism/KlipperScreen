"""
3DISM QALAM — Guided Bed Leveling Wizard
=========================================
Matches stock bed_level.py grid layout (proven to fit 800x480):
  grid(4 cols x 2 rows, homogeneous):
    col 0: buttons stacked vertically (rows 0-1)
    cols 1-3: bedgrid (3x3 screw map, spans rows 0-1)

After probing, tapping a screw re-probes only that one (via custom extra).
"""

import logging
import math
import re

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib
from ks_includes.screen_panel import ScreenPanel

GREEN = "#22c55e"
YELLOW = "#eab308"
ORANGE = "#f97316"
RED = "#ef4444"
DIM = "#6b7280"
WHITE = "#e5e7eb"

LEVEL_THRESHOLD = 6  # minutes


def format_adjust(sign, adjust):
    """Show raw reading: 'CW 01:20' (1 full turn, 20 minutes)."""
    return f"{sign} {adjust}"


def to_mins(adjust):
    try:
        p = adjust.split(":")
        return int(p[0]) * 60 + int(p[1])
    except (ValueError, IndexError):
        return 999


def screw_color(mins):
    if mins < LEVEL_THRESHOLD:
        return GREEN
    if mins < 15:
        return YELLOW
    if mins < 30:
        return ORANGE
    return RED


class Panel(ScreenPanel):

    def __init__(self, screen, title):
        title = title or _("Bed Level")
        super().__init__(screen, title)

        self.x_offset = 0
        self._zlevel_done = False  # Z_TILT runs once per session, not per retry
        self.y_offset = 0
        self.screw_dict = {}
        self.screw_results = {}
        self.has_results = False
        self.is_probing = False
        self.focused_screw = None
        self.probe_count = 0
        self.poll_timer = None
        self.use_custom = False
        self.horizontal_move_z = 10
        self.horizontal_speed = 350
        self.lift_speed = 5

        self._parse_config()
        if "single_screw_probe" in self._printer.get_config_section_list():
            self.use_custom = True

        # ── Exact same grid structure as stock bed_level.py ──────────
        grid = Gtk.Grid(row_homogeneous=True, column_homogeneous=True)

        # Col 0, Row 0: Motors Off
        self.buttons = {}
        self.buttons['dm'] = self._gtk.Button("motor-off", _("Disable Motors"), "color3")
        self.buttons['dm'].connect("clicked", self._motors_off)
        grid.attach(self.buttons['dm'], 0, 0, 1, 1)

        # Col 0, Row 1: Start / Screws Adjust
        self.buttons['start'] = self._gtk.Button("refresh", _("Level My Bed"), "color4")
        self.buttons['start'].connect("clicked", self._on_start)
        grid.attach(self.buttons['start'], 0, 1, 1, 1)

        # Cols 1-3, Rows 0-1: Bed grid
        bedgrid = Gtk.Grid()
        self._build_bed(bedgrid)
        grid.attach(bedgrid, 1, 0, 3, 2)

        self.content.add(grid)

    # ══════════════════════════════════════════════════════════════════
    # CONFIG
    # ══════════════════════════════════════════════════════════════════

    def _parse_config(self):
        if "screws_tilt_adjust" not in self._printer.get_config_section_list():
            return
        section = self._printer.get_config_section("screws_tilt_adjust")
        probe = self._printer.get_probe()
        if probe:
            self.x_offset = float(probe.get("x_offset", 0))
            self.y_offset = float(probe.get("y_offset", 0))
        raw = []
        names = {}
        for key, val in section.items():
            if key == "speed":
                self.horizontal_speed = float(val)
            elif key == "horizontal_move_z":
                self.horizontal_move_z = float(val)
            elif key == "probe_speed":
                self.lift_speed = float(val)
            elif key.endswith("_name"):
                names[key.replace("_name", "")] = val
            else:
                m = re.match(r"([\-0-9\.]+)\s*,\s*([\-0-9\.]+)", val)
                if m:
                    raw.append({"key": key,
                                "x": float(m[1]) + self.x_offset,
                                "y": float(m[2]) + self.y_offset})
        if not raw:
            return
        xs = {s["x"] for s in raw}
        ys = {s["y"] for s in raw}
        mnx, mxx = min(xs), max(xs)
        mny, mxy = min(ys), max(ys)
        mdx = round((mnx + mxx) / 2)
        mdy = round((mny + mxy) / 2)
        md = math.floor(min(mxx - mnx, mxy - mny) / 3)
        rem = [[s["x"], s["y"], s["key"]] for s in raw]
        tgts = {
            "bl": (mnx, mxy), "bm": (mdx, mxy), "br": (mxx, mxy),
            "lm": (mnx, mdy), "center": (mdx, mdy), "rm": (mxx, mdy),
            "fl": (mnx, mny), "fm": (mdx, mny), "fr": (mxx, mny),
        }
        for pk, tgt in tgts.items():
            if not rem:
                break
            c = min(rem, key=lambda s: math.hypot(s[0]-tgt[0], s[1]-tgt[1]))
            if math.hypot(c[0]-tgt[0], c[1]-tgt[1]) <= md:
                rem.remove(c)
                n = names.get(c[2], c[2])
                self.screw_dict[pk] = {
                    "pos": [c[0], c[1]], "config_key": c[2],
                    "name": n.replace("screw", "").strip().title()
                            if "screw" in n.lower() else n.title(),
                }

    # ══════════════════════════════════════════════════════════════════
    # BED MAP
    # ══════════════════════════════════════════════════════════════════

    def _build_bed(self, bedgrid):
        icon_map = {
            "fl": "bed-level-b-l", "fm": "bed-level-b-m", "fr": "bed-level-b-r",
            "lm": "bed-level-l-m", "center": "bed-level-center",
            "rm": "bed-level-r-m",
            "bl": "bed-level-t-l", "bm": "bed-level-t-m", "br": "bed-level-t-r",
        }
        layout = {
            "bl": (0, 0), "bm": (1, 0), "br": (2, 0),
            "lm": (0, 1), "center": (1, 1), "rm": (2, 1),
            "fl": (0, 2), "fm": (1, 2), "fr": (2, 2),
        }

        self.screw_btns = {}
        self.screw_lbls = {}

        for pk, (col, row) in layout.items():
            if pk not in self.screw_dict:
                bedgrid.attach(Gtk.Label(label=""), col, row, 1, 1)
                continue

            icon = icon_map.get(pk, "bed-level-center")
            btn = self._gtk.Button(icon, scale=2)
            btn.connect("clicked", self._on_screw_tap, pk)
            btn.set_no_show_all(True)
            btn.show()
            self.screw_btns[pk] = btn
            self.screw_lbls[pk] = btn  # We'll set label on the button itself

            bedgrid.attach(btn, col, row, 1, 1)

    # ══════════════════════════════════════════════════════════════════
    # ACTIONS
    # ══════════════════════════════════════════════════════════════════

    def _on_start(self, widget=None):
        if self.is_probing:
            return
        self.probe_count += 1
        self.focused_screw = None
        self.screw_results.clear()
        self._set_probing()
        self._home()
        if self.use_custom:
            self._screen._ws.klippy.gcode_script(
                "PROBE_ALL_SCREWS_SEQUENTIAL")
            self._start_poll()
        else:
            self._screen._ws.klippy.gcode_script("SCREWS_TILT_CALCULATE")

    def _on_screw_tap(self, widget, pk):
        if self.is_probing:
            return

        if not self.has_results:
            # Before first probe — just move nozzle there
            self._move_to(self.screw_dict[pk]["pos"])
            return

        r = self.screw_results.get(pk, {})
        if r.get("is_base"):
            self.buttons['start'].set_label(_("Reference"))
            return

        # Re-probe just this screw
        self.focused_screw = pk
        self.probe_count += 1
        self._set_probing()
        self._highlight(pk)

        config_key = self.screw_dict[pk]["config_key"]
        self._home()
        if self.use_custom:
            self._screen._ws.klippy.gcode_script(
                f"PROBE_SINGLE_SCREW TARGET={config_key}")
            self._start_poll()
        else:
            self._screen._ws.klippy.gcode_script("SCREWS_TILT_CALCULATE")

    def _home(self):
        if self._printer.get_stat("toolhead", "homed_axes") != "xyz":
            self._screen._ws.klippy.gcode_script("G28")
        # Z_TILT levels the gantry; turning bed screws doesn't change gantry
        # tilt. So we Z_TILT once at the start of the session and skip it on
        # every subsequent retry — saves 30-60s per screw-adjustment round.
        if self._printer.config_section_exists("z_tilt"):
            if not self._zlevel_done:
                self._screen._ws.klippy.gcode_script("Z_TILT_ADJUST")
                self._zlevel_done = True
            else:
                self._screen._ws.klippy.gcode_script(
                    "M118 echo: gantry already leveled — skipping Z_TILT_ADJUST")

    def _move_to(self, pos):
        if self._printer.get_stat("toolhead", "homed_axes") != "xyz":
            self._screen._ws.klippy.gcode_script("G28")
        self._screen._ws.klippy.gcode_script(
            f"G90\nG1 Z{self.horizontal_move_z} F{self.lift_speed * 60}\n"
            f"G1 X{pos[0]} Y{pos[1]} F{self.horizontal_speed * 60}\n"
            f"G1 Z0.5 F{self.lift_speed * 60}\n")

    def _motors_off(self, widget):
        self._screen._ws.klippy.gcode_script("M18")
        # Motors disabled — gantry may have drifted; re-Z_TILT next time
        self._zlevel_done = False

    # ══════════════════════════════════════════════════════════════════
    # UI STATE
    # ══════════════════════════════════════════════════════════════════

    def _set_probing(self):
        self.is_probing = True
        self.buttons['start'].set_sensitive(False)
        self.buttons['start'].set_label(_("Probing..."))
        for b in self.screw_btns.values():
            b.set_sensitive(False)

    def _set_ready(self):
        self.is_probing = False
        self.buttons['start'].set_sensitive(True)
        self.buttons['start'].set_label(_("Re-probe All"))
        for b in self.screw_btns.values():
            b.set_sensitive(True)

    def _update_btn(self, pk, sign, adjust, is_base, mins):
        if pk not in self.screw_btns:
            return
        btn = self.screw_btns[pk]
        if is_base:
            btn.set_label(_("Reference"))
            btn.set_image(self._gtk.Image("home"))
        elif mins < LEVEL_THRESHOLD:
            btn.set_label(f"{sign} {adjust}")
            btn.set_image(self._gtk.Image("complete"))
        else:
            btn.set_label(f"{sign} {adjust}")
            btn.set_image(self._gtk.Image(sign.lower()))

    def _highlight(self, active):
        for pk, btn in self.screw_btns.items():
            if pk == active:
                self._css(btn, f"button {{ border: 3px solid {GREEN}; }}")
            else:
                self._css(btn, "button { border: none; }")

    # ══════════════════════════════════════════════════════════════════
    # POLLING (custom probe)
    # ══════════════════════════════════════════════════════════════════

    def _start_poll(self):
        if self.poll_timer:
            GLib.source_remove(self.poll_timer)
        self.poll_timer = GLib.timeout_add(1500, self._poll)

    def _stop_poll(self):
        if self.poll_timer:
            GLib.source_remove(self.poll_timer)
            self.poll_timer = None

    def _poll(self):
        if not self.is_probing:
            return False
        idle = self._printer.get_stat("idle_timeout", "state")
        if idle and idle.lower() == "printing":
            return True
        self._stop_poll()
        self._screen._ws.send_method(
            "printer.objects.query",
            {"objects": {"single_screw_probe": None}},
            self._on_api)
        return False

    def _on_api(self, response, method=None, params=None):
        try:
            ssp = response.get("result", {}).get("status", {}).get(
                "single_screw_probe", {})
            results = ssp.get("results", {})
            if results:
                self._ingest(results, custom=True)
                return
        except Exception as e:
            logging.warning(f"QALAM bed level: {e}")
        self._set_ready()
        self.buttons['start'].set_label(_("Retry"))

    # ══════════════════════════════════════════════════════════════════
    # INGEST RESULTS
    # ══════════════════════════════════════════════════════════════════

    def _ingest(self, results, custom=False):
        self.has_results = True
        self._set_ready()

        if custom:
            for ck, r in results.items():
                pk = self._ck_to_pk(ck)
                if pk is None:
                    continue
                mins = r.get("minutes", to_mins(r.get("adjust", "99:99")))
                if isinstance(mins, str):
                    mins = to_mins(r.get("adjust", "99:99"))
                self.screw_results[pk] = {
                    "sign": r.get("sign", "CW"),
                    "adjust": r.get("adjust", "00:00"),
                    "is_base": r.get("is_base", False),
                    "minutes": mins,
                }
                self._update_btn(pk, r.get("sign", "CW"),
                                 r.get("adjust", "00:00"),
                                 r.get("is_base", False), mins)
        else:
            section = self._printer.get_config_section("screws_tilt_adjust")
            for ck, r in results.items():
                pk = self._sta_to_pk(ck, section)
                if pk is None:
                    continue
                mins = to_mins(r.get("adjust", "99:99"))
                self.screw_results[pk] = {
                    "sign": r.get("sign", "CW"),
                    "adjust": r.get("adjust", "00:00"),
                    "is_base": r.get("is_base", False),
                    "minutes": mins,
                }
                self._update_btn(pk, r["sign"], r["adjust"],
                                 r["is_base"], mins)

        # After focused single-screw probe, move nozzle there
        if self.focused_screw:
            pk = self.focused_screw
            self.focused_screw = None
            self._highlight(pk)
            r = self.screw_results.get(pk, {})
            if r and not r.get("is_base"):
                self._move_to(self.screw_dict[pk]["pos"])

        # Show summary on start button
        off = sum(1 for r in self.screw_results.values()
                  if not r.get("is_base") and r.get("minutes", 0) >= LEVEL_THRESHOLD)
        if off == 0:
            self.buttons['start'].set_label(_("Bed Level!"))
            self._highlight(None)
        else:
            self.buttons['start'].set_label(
                _("Re-probe All") + f" ({off} left)")

    def _ck_to_pk(self, config_key):
        for pk, info in self.screw_dict.items():
            if info["config_key"] == config_key:
                return pk
        return None

    def _sta_to_pk(self, config_key, section):
        if config_key not in section:
            return None
        try:
            x, y = section[config_key].split(",")
            x = float(x.strip()) + self.x_offset
            y = float(y.strip()) + self.y_offset
            for pk, info in self.screw_dict.items():
                if abs(info["pos"][0]-x) < 1 and abs(info["pos"][1]-y) < 1:
                    return pk
        except (ValueError, IndexError):
            pass
        return None

    # ══════════════════════════════════════════════════════════════════
    # KLIPPER STATUS (fallback for SCREWS_TILT_CALCULATE)
    # ══════════════════════════════════════════════════════════════════

    def process_update(self, action, data):
        if action != "notify_status_update":
            return
        if "single_screw_probe" in data:
            ssp = data["single_screw_probe"]
            if "results" in ssp and ssp["results"]:
                self._ingest(ssp["results"], custom=True)
                return
        if "screws_tilt_adjust" not in data:
            return
        sta = data["screws_tilt_adjust"]
        if "error" in sta:
            self._set_ready()
            self.buttons['start'].set_label(_("Error - Retry"))
            return
        if "results" in sta:
            self._ingest(sta["results"], custom=False)

    def process_busy(self, busy):
        for b in self.screw_btns.values():
            b.set_sensitive(not busy)

    def activate(self):
        # Fresh entry to panel = re-level gantry on next probe sequence.
        # If user wants to skip and force same session-level state, just
        # don't leave the panel between probe rounds.
        self._zlevel_done = False

    def deactivate(self):
        self._stop_poll()

    @staticmethod
    def _css(widget, css):
        try:
            p = Gtk.CssProvider()
            p.load_from_data(css.encode())
            widget.get_style_context().add_provider(
                p, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        except Exception:
            pass
