"""
3DISM QALAM - Print Panel
Bambu-lab inspired, green-on-black, clean cards. Matches qalam_filament.py
and qalam_move.py.

Replaces the default 'gcodes' panel with a simplified, themed file
browser tailored for shop-floor use:
  - 3-column thumbnail grid (newest first)
  - Single-tap a card → confirm dialog → start print
  - One header button: Refresh

Rename / delete / sort / folder management remain available via Mainsail
web UI; this panel deliberately stays minimal so an operator with
seconds to spare can hit Print and walk away.
Copyright (C) 2026  3DISM
"""

import json
import logging
import os
import urllib.request
from datetime import datetime

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib, Pango
from ks_includes.screen_panel import ScreenPanel

# ----- Design language (same as qalam_filament.py / qalam_move.py) -----------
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

CSS_CARD = (
    f"button {{"
    f"  background: {CARD_BG};"
    f"  border: 1px solid {CARD_BORDER};"
    f"  border-radius: 12px;"
    f"  padding: 6px;"
    f"}}"
    f" button:active {{ background: {CARD_BG_HI}; }}"
)

CSS_HEADER_BTN = (
    f"button {{"
    f"  background: {CARD_BG};"
    f"  border: 1px solid {CARD_BORDER};"
    f"  border-radius: 8px;"
    f"  padding: 6px 16px;"
    f"  color: {WHITE};"
    f"}}"
    f" button:active {{ background: {CARD_BG_HI}; }}"
)

# USB folder tile — distinct green border so it stands out as a folder, not a file
CSS_USB_CARD = (
    f"button {{"
    f"  background: {CARD_BG};"
    f"  border: 2px solid {GREEN};"
    f"  border-radius: 12px;"
    f"  padding: 6px;"
    f"}}"
    f" button:active {{ background: {CARD_BG_HI}; }}"
)


def _format_size(b):
    """Bytes -> human readable string."""
    if not b:
        return "—"
    for unit in ("B", "KB", "MB", "GB"):
        if b < 1024:
            return f"{b:.0f} {unit}" if unit == "B" else f"{b:.1f} {unit}"
        b /= 1024
    return f"{b:.1f} TB"


def _format_date(ts):
    if not ts:
        return ""
    try:
        return datetime.fromtimestamp(ts).strftime("%d %b %H:%M")
    except Exception:
        return ""


class Panel(ScreenPanel):

    # 3DISM PANEL RESCALE - runtime adaptation for non-1024x600 LCDs
    def _scaled_h(self, h):
        """Scale a hardcoded pixel height to the runtime screen.
        Reference design: 1024×600. Clamped at 1.0 (never upscales)."""
        if not hasattr(self, '_qalam_h_scale'):
            self._qalam_h_scale = min(getattr(self._screen, 'height', 600) / 600.0, 1.0)
        return int(h * self._qalam_h_scale) if h > 0 else h

    def _scaled_w(self, w):
        """Scale a hardcoded pixel width to the runtime screen.
        Reference design: 1024×600. Clamped at 1.0 (never upscales)."""
        if not hasattr(self, '_qalam_w_scale'):
            self._qalam_w_scale = min(getattr(self._screen, 'width', 1024) / 1024.0, 1.0)
        return int(w * self._qalam_w_scale) if w > 0 else w

    def __init__(self, screen, title):
        title = title or _("Print")
        super().__init__(screen, title)

        self.cards = {}        # path -> Gtk.Button (card widget)
        self.files_state = {}  # path -> dict (latest known file info)
        self.cur_dir = "gcodes"
        self.usb_mode = False  # True when inside the USB folder view

        # ---- root layout (matches qalam_filament.py shape) ----
        main = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4,
                       margin_start=self._scaled_w(6), margin_end=self._scaled_w(6),
                       margin_top=self._scaled_h(4), margin_bottom=self._scaled_h(4),
                       hexpand=True, vexpand=True)
        main.pack_start(self._build_header(), False, False, 0)
        main.pack_start(self._build_grid(),   True,  True,  0)
        self.content.add(main)

    # =========================================================
    # HEADER — title + refresh
    # =========================================================
    def _build_header(self):
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6,
                      margin_start=self._scaled_w(2), margin_end=self._scaled_w(2))

        # Back button — visible only when inside the USB folder view
        self.back_btn = Gtk.Button()
        bl = Gtk.Label()
        bl.set_markup(
            f'<span size="medium" weight="bold" color="{WHITE}">'
            f'←  Back</span>')
        self.back_btn.add(bl)
        self.back_btn.set_size_request(self._scaled_w(-1), self._scaled_h(44))
        self.back_btn.connect("clicked", lambda *_: self._exit_usb_mode())
        self._apply_css(self.back_btn, CSS_HEADER_BTN)
        self.back_btn.set_no_show_all(True)
        bar.pack_start(self.back_btn, False, False, 0)

        self.title_lbl = Gtk.Label()
        self.title_lbl.set_markup(
            f'<span size="large" weight="bold" color="{WHITE}">'
            f'Saved Prints</span>')
        self.title_lbl.set_halign(Gtk.Align.START)
        self.title_lbl.set_margin_start(6)
        bar.pack_start(self.title_lbl, True, True, 0)

        # File counter — "23 files"
        self.counter = Gtk.Label()
        self.counter.set_markup(
            f'<span size="small" color="{SUBTEXT}">loading…</span>')
        self.counter.set_margin_end(8)
        bar.pack_start(self.counter, False, False, 0)

        # Refresh button
        refresh = Gtk.Button()
        rl = Gtk.Label()
        rl.set_markup(
            f'<span size="medium" weight="bold" color="{WHITE}">'
            f'⟳  Refresh</span>')
        refresh.add(rl)
        refresh.set_size_request(self._scaled_w(-1), self._scaled_h(44))
        refresh.connect("clicked", lambda *_: self._refresh_files())
        self._apply_css(refresh, CSS_HEADER_BTN)
        bar.pack_end(refresh, False, False, 0)
        return bar

    # =========================================================
    # GRID — scrollable thumbnail grid
    # =========================================================
    def _build_grid(self):
        cols = 2 if self._screen.vertical_mode else 3
        # Thumbnail size — keep it big enough to recognise the print but
        # small enough to fit ~6 cards on one screen without scrolling.
        # 3 cols on 1024-px wide → ~300 px each → thumb ~180 px square.
        self.thumb_size = (
            self._gtk.img_scale * self._gtk.button_image_scale * 2.2)

        self.flowbox = Gtk.FlowBox(
            selection_mode=Gtk.SelectionMode.NONE,
            min_children_per_line=cols, max_children_per_line=cols,
            row_spacing=8, column_spacing=8,
            homogeneous=True,
        )
        # Newest first — sort by date desc.
        self.flowbox.set_sort_func(self._sort_by_date_desc, None)

        self.scroll = self._gtk.ScrolledWindow()
        self.scroll.add(self.flowbox)
        return self.scroll

    @staticmethod
    def _sort_by_date_desc(a, b, _):
        try:
            da = a.get_child().date if a.get_child() else 0
            db = b.get_child().date if b.get_child() else 0
            return (db or 0) - (da or 0)
        except Exception:
            return 0

    # =========================================================
    # FILE LOADING
    # =========================================================
    def activate(self):
        # Hook into KlipperScreen's file manager — it pushes
        # add/remove/update events for files via this callback.
        self._screen.files.add_callback(self._files_callback)
        # Always start at root view on (re-)entry. If user previously
        # navigated INTO the USB folder and left the Print panel via the
        # KS menu (not our Back button), usb_mode would be sticky-True
        # and they'd see the USB view again on next entry. Reset here.
        self.usb_mode = False
        if hasattr(self, 'back_btn'):
            self.back_btn.set_visible(False)
        if hasattr(self, 'title_lbl'):
            self.title_lbl.set_markup(
                f'<span size="large" weight="bold" color="{WHITE}">'
                f'Saved Prints</span>')
        self._refresh_files()

    def deactivate(self):
        try:
            self._screen.files.remove_callback(self._files_callback)
        except Exception:
            pass

    def _refresh_files(self):
        self.counter.set_markup(
            f'<span size="small" color="{SUBTEXT}">loading…</span>')
        # Clear current grid.
        for child in list(self.flowbox.get_children()):
            self.flowbox.remove(child)
        self.cards.clear()
        # Use moonraker's recursive list endpoint so we can find USB/ files
        # without making multiple klippy.get_dir_info calls.
        try:
            with urllib.request.urlopen(
                "http://localhost:7125/server/files/list?root=gcodes",
                timeout=5,
            ) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            all_files = data.get("result", [])
            self._render_files(all_files)
        except Exception as e:
            logging.exception("file list failed: %s", e)
            self.counter.set_markup(
                f'<span size="small" color="{ERROR}">load failed</span>')

    def _render_files(self, all_files):
        """Filter the recursive moonraker file list per current view mode
        (root vs USB folder) and add cards / USB-folder-tile to the flowbox."""
        GCODE_EXTS = (".gcode", ".gco", ".g")
        n = 0
        has_usb_files = False

        for item in all_files:
            path = item.get("path", "")
            if not path or os.path.basename(path).startswith("."):
                continue
            if os.path.splitext(path)[1].lower() not in GCODE_EXTS:
                continue

            is_in_usb = path.startswith("USB/")
            if is_in_usb:
                has_usb_files = True

            if self.usb_mode:
                # Show ONLY files inside USB/ (any depth)
                if not is_in_usb:
                    continue
                self._add_card(path, item)
                n += 1
            else:
                # Root view: show only top-level files (no path separator)
                if "/" in path:
                    continue
                self._add_card(path, item)
                n += 1

        # Auto-back-out if USB unplugged while in USB mode
        if self.usb_mode and not has_usb_files:
            self.usb_mode = False
            self.back_btn.set_visible(False)
            self.title_lbl.set_markup(
                f'<span size="large" weight="bold" color="{WHITE}">'
                f'Saved Prints</span>')

        # Add USB folder tile at root when a USB drive with gcodes is mounted
        if not self.usb_mode and has_usb_files:
            self._add_usb_folder_tile()

        if self.usb_mode:
            label = f"{n} USB file{'s' if n != 1 else ''}"
        else:
            label = f"{n} file{'s' if n != 1 else ''}"
            if has_usb_files:
                label += " + USB"
        self.counter.set_markup(
            f'<span size="small" color="{SUBTEXT}">{label}</span>')
        self.flowbox.invalidate_sort()
        self.flowbox.show_all()

    def _add_usb_folder_tile(self):
        """Special green-bordered USB folder tile (only at root, when USB is
        attached). Tapping it switches into usb_mode (recursive view)."""
        key = "__USB_FOLDER__"
        if key in self.cards:
            return

        card = Gtk.Button()
        card.connect("clicked", lambda *_: self._enter_usb_mode())
        self._apply_css(card, CSS_USB_CARD)

        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)

        # Big icon
        icon = Gtk.Label()
        icon.set_markup(
            f'<span size="xx-large" color="{GREEN}">▣</span>')
        icon.set_halign(Gtk.Align.CENTER)
        inner.pack_start(icon, True, True, 0)

        # Folder name
        name = Gtk.Label()
        name.set_markup(
            f'<span size="medium" weight="bold" color="{WHITE}">USB</span>')
        name.set_halign(Gtk.Align.CENTER)
        inner.pack_start(name, False, False, 0)

        # Subtitle
        sub = Gtk.Label()
        sub.set_markup(
            f'<span size="small" color="{SUBTEXT}">tap to browse</span>')
        sub.set_halign(Gtk.Align.CENTER)
        inner.pack_start(sub, False, False, 4)

        card.add(inner)
        # Sort key — make USB tile appear first (top-left) by setting a huge
        # date so the desc-by-date sort puts it ahead of everything.
        card.date = 9_999_999_999
        card.size = 0
        card.basename = ""
        self.cards[key] = card
        self.flowbox.add(card)

    def _enter_usb_mode(self):
        self.usb_mode = True
        self.back_btn.set_visible(True)
        self.title_lbl.set_markup(
            f'<span size="large" weight="bold" color="{WHITE}">'
            f'USB Drive</span>')
        self._refresh_files()

    def _exit_usb_mode(self):
        self.usb_mode = False
        self.back_btn.set_visible(False)
        self.title_lbl.set_markup(
            f'<span size="large" weight="bold" color="{WHITE}">'
            f'Saved Prints</span>')
        self._refresh_files()

    def _files_callback(self, action, fname, *args):
        """Live updates from the file manager."""
        if action in ("file_added", "file_changed"):
            # Re-query for the new file's metadata; simplest is full refresh.
            self._refresh_files()
        elif action == "file_deleted":
            card = self.cards.pop(fname, None)
            if card is not None:
                parent = card.get_parent()
                if parent is not None:
                    self.flowbox.remove(parent)

    # =========================================================
    # CARD WIDGET
    # =========================================================
    def _add_card(self, path, item):
        if path in self.cards:
            return  # de-dup

        card = Gtk.Button()
        card.connect("clicked", self._confirm_print, path)
        self._apply_css(card, CSS_CARD)

        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)

        # ---- Thumbnail / icon ---------------------------------
        thumb = Gtk.Image()
        ts = int(self.thumb_size)
        try:
            pix = self.get_file_image(path, ts, ts, small=False)
        except Exception:
            pix = None
        if pix is not None:
            thumb.set_from_pixbuf(pix)
        else:
            thumb = self._gtk.Image("file", ts, ts)
        thumb.set_halign(Gtk.Align.CENTER)
        inner.pack_start(thumb, False, False, 0)

        # ---- Filename (without .gcode extension) -------------
        name = Gtk.Label(
            ellipsize=Pango.EllipsizeMode.END,
            wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
            lines=2, max_width_chars=24,
            justify=Gtk.Justification.CENTER, xalign=0.5,
        )
        basename = os.path.splitext(os.path.basename(path))[0]
        name.set_markup(
            f'<span size="medium" weight="bold" color="{WHITE}">'
            f'{GLib.markup_escape_text(basename)}</span>')
        name.set_halign(Gtk.Align.CENTER)
        inner.pack_start(name, False, False, 0)

        # ---- Meta line: size · date ---------------------------
        meta = Gtk.Label()
        meta.set_markup(
            f'<span size="small" color="{SUBTEXT}">'
            f'{_format_size(item.get("size"))}'
            f'  ·  {_format_date(item.get("modified"))}</span>')
        meta.set_halign(Gtk.Align.CENTER)
        inner.pack_start(meta, False, False, 0)

        card.add(inner)

        # Stash sort metadata on the card itself so the FlowBox sort
        # function can read it without doing dict lookups.
        card.date = item.get("modified", 0) or 0
        card.size = item.get("size", 0) or 0
        card.basename = basename.casefold()

        self.cards[path] = card
        self.flowbox.add(card)
        # show_all is called from the loader after all cards are added.

    # =========================================================
    # PRINT CONFIRMATION DIALOG
    # =========================================================
    def _confirm_print(self, w, path):
        # Use KlipperScreen's standard dialog so it matches the rest of
        # the system. Two buttons: Print / Cancel. (We deliberately
        # don't show Delete here — the user can do that from Mainsail.)
        action = _("Print")
        buttons = [
            {"name": action,    "response": Gtk.ResponseType.OK,
             "style": "dialog-primary"},
            {"name": _("Cancel"), "response": Gtk.ResponseType.CANCEL,
             "style": "dialog-secondary"},
        ]

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                       spacing=8, vexpand=True)

        # Big thumbnail in the dialog
        if self._screen.vertical_mode:
            w_px = self._screen.width * .85
            h_px = (self._screen.height
                    - self._gtk.dialog_buttons_height
                    - self._gtk.font_size * 6) * .55
        else:
            w_px = self._screen.width * .45
            h_px = (self._screen.height
                    - self._gtk.dialog_buttons_height
                    - self._gtk.font_size * 6)
        try:
            pix = self.get_file_image(path, w_px, h_px)
        except Exception:
            pix = None
        if pix is not None:
            img = Gtk.Image.new_from_pixbuf(pix)
            body.pack_start(img, True, True, 0)

        # File name
        nm = Gtk.Label(
            wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
            ellipsize=Pango.EllipsizeMode.END, lines=2,
        )
        nm.set_markup(
            f'<span size="large" weight="bold">'
            f'{GLib.markup_escape_text(os.path.basename(path))}</span>')
        body.pack_start(nm, False, False, 0)

        # File-info line (estimated time, filament used, etc — provided
        # by the parent class get_file_info_extended()).
        try:
            info_str = self.get_file_info_extended(path)
        except Exception:
            info_str = ""
        if info_str:
            info = Gtk.Label(
                use_markup=True,
                ellipsize=Pango.EllipsizeMode.END,
                wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
            )
            info.set_markup(info_str)
            body.pack_start(info, False, False, 0)

        self._gtk.Dialog(f'{action}: {os.path.basename(path)}',
                         buttons, body, self._on_print_response, path)

    def _on_print_response(self, dialog, response_id, path):
        self._gtk.remove_dialog(dialog)
        if response_id == Gtk.ResponseType.OK:
            logging.info("Starting print: %s", path)
            try:
                self._screen._ws.klippy.print_start(path)
            except Exception as e:
                logging.exception("print_start failed: %s", e)
                self._screen.show_popup_message(
                    _("Failed to start print: %s") % e)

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
