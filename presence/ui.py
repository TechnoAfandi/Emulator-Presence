from __future__ import annotations

import copy
import logging
import os
import queue
import sys
import threading
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import messagebox

import customtkinter as ctk
from PIL import Image, ImageDraw

from . import __version__, startup
from .artwork import Artwork
from .config import CONFIG_PATH, DATA_DIR, Profile, Settings, clone, save_settings, validate
from .detection import RunningApp, available_processes
from .engine import PresenceEngine, Snapshot, build_activity


BG = "#141c2b"
SIDEBAR = "#1b2538"
PANEL = "#202c42"
INPUT = "#172235"
LINE = "#35435d"
TEXT = "#edf2fc"
MUTED = "#a1afc5"
ACCENT = "#bdcaff"
HOVER = "#33466b"
GREEN = "#8ad4bf"
AMBER = "#f2cc88"
FONT = "Segoe UI"
PORTAL_URL = "https://discord.com/developers/applications"


def icon_image(size=64):
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, size - 1, size - 1), radius=size // 4, fill=SIDEBAR)
    draw.rounded_rectangle((size * .17, size * .29, size * .83, size * .72), radius=size // 8, fill=ACCENT)
    draw.line((size * .28, size * .50, size * .44, size * .50), fill=BG, width=max(2, size // 20))
    draw.line((size * .36, size * .42, size * .36, size * .58), fill=BG, width=max(2, size // 20))
    for x, y in ((.64, .46), (.72, .56)):
        draw.ellipse((size * (x - .035), size * (y - .035), size * (x + .035), size * (y + .035)), fill=BG)
    return image


def label(parent, text, size=13, color=TEXT, bold=False, **kwargs):
    kwargs.setdefault("anchor", "w")
    kwargs.setdefault("justify", "left")
    return ctk.CTkLabel(parent, text=text, font=(FONT, size, "bold" if bold else "normal"),
                        text_color=color, **kwargs)


def button(parent, text, command, primary=False, **kwargs):
    return ctk.CTkButton(parent, text=text, command=command, height=36, corner_radius=8,
                         font=(FONT, 13, "bold" if primary else "normal"),
                         fg_color=ACCENT if primary else PANEL, hover_color="#d1dbff" if primary else HOVER,
                         text_color=BG if primary else TEXT, **kwargs)


class PresenceApp(ctk.CTk):
    def __init__(self, settings: Settings, *, minimized=False, show_event=None, config_path=CONFIG_PATH):
        ctk.set_appearance_mode("dark")
        # Polygon rendering avoids dependence on a separately installed shape font.
        ctk.DrawEngine.preferred_drawing_method = "polygon_shapes"
        super().__init__()
        self.title("Emulator Presence")
        self.geometry("1160x810")
        self.minsize(1060, 700)
        self.configure(fg_color=BG)
        self.settings = settings
        self.config_path = config_path
        self.show_event = show_event
        self.current_id = settings.profiles[0].id if settings.profiles else None
        self.current_view = "profile"
        self.snapshot = Snapshot()
        self.engine = PresenceEngine(settings)
        self.commands: queue.Queue[str] = queue.Queue()
        self.tray = None
        self.quitting = False
        self.form_vars = {}
        self.sidebar_signature = None
        self.cover_key = None
        self.cover_image = None
        self._build_layout()
        self._build_tray()
        self.protocol("WM_DELETE_WINDOW", self._close_window)
        self.bind("<Control-s>", lambda _: self._save_current())
        self.bind("<Control-q>", lambda _: self._quit())
        self._render_editor()
        self._refresh_sidebar()
        self.engine.start()
        self.after(200, self._tick)
        self.after(100, self._set_icon)
        if minimized and self.tray:
            self.withdraw()

    def _set_icon(self):
        try:
            path = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent)) / "assets" / "presence.ico"
            if path.exists():
                self.iconbitmap(str(path))
        except tk.TclError:
            pass

    def _build_layout(self):
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        rail = ctk.CTkFrame(self, width=222, corner_radius=0, fg_color=SIDEBAR)
        rail.grid(row=0, column=0, sticky="nsew")
        rail.grid_propagate(False)
        rail.grid_columnconfigure(0, weight=1)
        rail.grid_rowconfigure(3, weight=1)
        label(rail, "Emulator\nPresence", 24, bold=True).grid(row=0, column=0, sticky="w", padx=24, pady=(28, 4))
        label(rail, "Play. We’ll take it from here.", 11, MUTED).grid(row=1, column=0, sticky="w", padx=24, pady=(0, 28))
        label(rail, "Your emulators", 12, MUTED).grid(row=2, column=0, sticky="w", padx=24, pady=(0, 10))
        self.profile_list = ctk.CTkScrollableFrame(rail, fg_color="transparent", corner_radius=0)
        self.profile_list.grid(row=3, column=0, sticky="nsew", padx=12)
        self.profile_list.grid_columnconfigure(0, weight=1)
        bottom = ctk.CTkFrame(rail, fg_color="transparent")
        bottom.grid(row=4, column=0, sticky="ew", padx=16, pady=20)
        button(bottom, "+  Add emulator", self._add_profile).pack(fill="x", pady=(0, 8))
        button(bottom, "Settings & connection", self._show_settings).pack(fill="x", pady=(0, 16))
        self.pause_button = button(bottom, "Pause presence", self._toggle_pause)
        self.pause_button.pack(fill="x", pady=(0, 8))
        button(bottom, "Quit", self._quit).pack(fill="x")
        label(bottom, f"Local companion  ·  v{__version__}", 11, MUTED).pack(pady=(16, 0))

        content = ctk.CTkFrame(self, fg_color="transparent")
        content.grid(row=0, column=1, sticky="nsew", padx=28, pady=24)
        content.grid_columnconfigure(0, weight=1)
        content.grid_rowconfigure(1, weight=1)
        status_bar = ctk.CTkFrame(content, fg_color=SIDEBAR, corner_radius=12)
        status_bar.grid(row=0, column=0, sticky="ew", pady=(0, 24))
        status_bar.grid_columnconfigure(0, weight=1)
        self.status_label = label(status_bar, "●  Starting", 13, ACCENT, True)
        self.status_label.grid(row=0, column=0, sticky="w", padx=18, pady=(12, 0))
        self.status_message = label(status_bar, "Looking for your emulators…", 12, MUTED, wraplength=660)
        self.status_message.grid(row=1, column=0, sticky="w", padx=18, pady=(2, 12))
        button(status_bar, "Set up Discord", self._show_settings, width=125).grid(row=0, column=1, rowspan=2, padx=14)

        body = ctk.CTkFrame(content, fg_color="transparent")
        body.grid(row=1, column=0, sticky="nsew")
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(0, weight=1)
        self.editor = ctk.CTkFrame(body, fg_color="transparent")
        self.editor.grid(row=0, column=0, sticky="nsew", padx=(0, 24))
        self.editor.grid_columnconfigure(0, weight=1)
        self.editor.grid_rowconfigure(1, weight=1)
        self.preview = ctk.CTkFrame(body, width=282, fg_color="transparent")
        self.preview.grid(row=0, column=1, sticky="ns")
        self.preview.grid_propagate(False)
        self.preview.pack_propagate(False)
        self.preview.grid_columnconfigure(0, weight=1)
        self._build_preview()

    def _build_preview(self):
        label(self.preview, "A look at your presence", 16, bold=True).pack(anchor="w", pady=(4, 5))
        self.preview_kind = label(self.preview, "Profile preview", 12, MUTED)
        self.preview_kind.pack(anchor="w", pady=(0, 20))
        card = ctk.CTkFrame(self.preview, fg_color=PANEL, corner_radius=14)
        card.pack(fill="x")
        label(card, "Playing a game", 12, MUTED).pack(anchor="w", padx=16, pady=(16, 12))
        activity_row = ctk.CTkFrame(card, fg_color="transparent")
        activity_row.pack(fill="x", padx=16)
        activity_row.grid_columnconfigure(1, weight=1)
        self.preview_icon = label(activity_row, "▶", 28, ACCENT, True, width=76, height=100,
                                  fg_color=HOVER, corner_radius=7, anchor="center")
        self.preview_icon.grid(row=0, column=0, rowspan=3, sticky="n", padx=(0, 12))
        self.preview_name = label(activity_row, "Kyty", 18, bold=True, wraplength=145)
        self.preview_name.grid(row=0, column=1, sticky="sw")
        self.preview_details = label(activity_row, "Game title", 13, wraplength=145)
        self.preview_details.grid(row=1, column=1, sticky="w", pady=(4, 0))
        self.preview_state = label(activity_row, "Playing on Kyty", 11, MUTED, wraplength=145)
        self.preview_state.grid(row=2, column=1, sticky="nw", pady=(2, 0))
        self.preview_elapsed = label(card, "00:00 elapsed", 12, GREEN)
        self.preview_elapsed.pack(anchor="w", padx=16, pady=(12, 16))
        artwork_row = ctk.CTkFrame(self.preview, fg_color="transparent")
        artwork_row.pack(fill="x", pady=(8, 0))
        self.cover_status = label(artwork_row, "Automatic game artwork", 11, MUTED, wraplength=180)
        self.cover_status.pack(side="left", fill="x", expand=True)
        ctk.CTkButton(artwork_row, text="Refresh", command=self._refresh_artwork, width=66, height=28,
                      fg_color=PANEL, hover_color=HOVER, text_color=TEXT, font=(FONT, 11)).pack(side="right")
        label(self.preview, "Detected right now", 14, bold=True).pack(anchor="w", pady=(22, 8))
        self.detected_name = label(self.preview, "Scanning…", 13, ACCENT, wraplength=280)
        self.detected_name.pack(anchor="w")
        self.detected_process = label(self.preview, "", 12, MUTED, wraplength=280)
        self.detected_process.pack(anchor="w", pady=(3, 0))
        self.detected_game = label(self.preview, "", 13, wraplength=280)
        self.detected_game.pack(anchor="w", pady=(8, 0))
        label(self.preview, "How switching works", 14, bold=True).pack(anchor="w", pady=(22, 8))
        label(self.preview, "Focus another emulator to switch.\nClose the emulator to clear presence.\nClose this window to keep watching\nfrom the notification tray.", 12, MUTED, wraplength=280).pack(anchor="w")
        self.feedback = label(self.preview, "", 12, GREEN, wraplength=280)
        self.feedback.pack(anchor="w", pady=(24, 0))

    def _profile(self):
        return next((profile for profile in self.settings.profiles if profile.id == self.current_id), None)

    def _refresh_sidebar(self):
        detected = {app.profile_id for app in self.snapshot.found}
        signature = (tuple((p.id, p.name, p.enabled, p.id in detected) for p in self.settings.profiles), self.current_id, self.current_view)
        if signature == self.sidebar_signature:
            return
        self.sidebar_signature = signature
        for child in self.profile_list.winfo_children():
            child.destroy()
        for row, profile in enumerate(self.settings.profiles):
            selected = self.current_view == "profile" and self.current_id == profile.id
            status = "Detected" if profile.id in detected else ("Not running" if profile.enabled else "Disabled")
            item = ctk.CTkButton(self.profile_list, text=f"{profile.name}\n{status}", anchor="w", height=64,
                                font=(FONT, 13), corner_radius=10,
                                fg_color=HOVER if selected else "transparent", hover_color=HOVER,
                                text_color=TEXT if selected else MUTED,
                                command=lambda pid=profile.id: self._select_profile(pid))
            item.grid(row=row, column=0, sticky="ew", pady=(0, 6))

    def _clear_editor(self):
        for child in self.editor.winfo_children():
            child.destroy()
        self.form_vars = {}

    def _field(self, parent, title, key, value, hint=""):
        label(parent, title, 12, bold=True).pack(anchor="w", pady=(14, 5))
        variable = tk.StringVar(value=value)
        self.form_vars[key] = variable
        entry = ctk.CTkEntry(parent, textvariable=variable, height=36, fg_color=INPUT,
                             border_color=LINE, text_color=TEXT, font=(FONT, 13), corner_radius=7)
        entry.pack(fill="x")
        if hint:
            label(parent, hint, 11, MUTED, wraplength=420).pack(anchor="w", pady=(4, 0))
        variable.trace_add("write", lambda *_: self._update_preview())
        return entry

    def _render_editor(self):
        self._clear_editor()
        profile = self._profile()
        if profile is None:
            label(self.editor, "Make room for your games", 25, bold=True).grid(row=0, column=0, sticky="w")
            button(self.editor, "Add an emulator", self._add_profile, True).grid(row=1, column=0, sticky="new", pady=30)
            return
        heading = ctk.CTkFrame(self.editor, fg_color="transparent")
        heading.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        label(heading, profile.name, 26, bold=True).pack(anchor="w")
        label(heading, "An automatic presence for this emulator.", 12, MUTED).pack(anchor="w", pady=(4, 0))
        scroll = ctk.CTkScrollableFrame(self.editor, fg_color="transparent", corner_radius=0)
        scroll.grid(row=1, column=0, sticky="nsew")
        self.form_vars["enabled"] = tk.BooleanVar(value=profile.enabled)
        ctk.CTkSwitch(scroll, text="Watch this emulator", variable=self.form_vars["enabled"],
                       font=(FONT, 13), progress_color=HOVER).pack(anchor="w", pady=(4, 4))
        self._field(scroll, "Profile name", "name", profile.name)
        self._field(scroll, "Executable names", "processes", ", ".join(profile.processes),
                    "Separate names with commas. Wildcards such as eden*.exe are supported.")
        button(scroll, "Choose a running app…", self._choose_process).pack(anchor="w", pady=(8, 0))
        self._field(scroll, "Presence name", "display_name", profile.display_name,
                    "The top line on Discord. {app} uses this profile’s name.")
        self._field(scroll, "Game name override", "game_override", profile.game_override,
                    "Leave empty to read the game from the emulator window.")
        self._field(scroll, "Details", "details", profile.details)
        self._field(scroll, "State", "state", profile.state,
                    "Text fields support {game}, {app}, and {process}.")
        self.form_vars["show_elapsed"] = tk.BooleanVar(value=profile.show_elapsed)
        ctk.CTkCheckBox(scroll, text="Show elapsed play time", variable=self.form_vars["show_elapsed"],
                         font=(FONT, 12), command=self._update_preview, fg_color=HOVER).pack(anchor="w", pady=(18, 4))
        self.form_vars["auto_artwork"] = tk.BooleanVar(value=profile.auto_artwork)
        ctk.CTkCheckBox(scroll, text="Find game artwork automatically", variable=self.form_vars["auto_artwork"],
                         font=(FONT, 12), command=self._update_preview, fg_color=HOVER).pack(anchor="w", pady=(14, 4))
        label(scroll, "Searches Wikipedia by game title and caches the cover.\nAn image entered below takes priority.", 11, MUTED).pack(anchor="w", pady=(2, 0))
        advanced = ctk.CTkFrame(scroll, fg_color="transparent")
        toggle = button(scroll, "Artwork & advanced options", lambda: self._toggle_advanced(advanced))
        toggle.pack(fill="x", pady=(18, 0))
        self._field(advanced, "Image asset key or URL", "large_image", profile.large_image,
                    "Optional override. Leave empty to use automatic game artwork.")
        self._field(advanced, "Image tooltip", "large_text", profile.large_text)
        self._field(advanced, "Application ID for this profile", "application_id", profile.application_id,
                    "Optional. Leave empty to use the shared ID in Settings.")
        self._field(advanced, "Only these executable paths", "executable_paths", "; ".join(profile.executable_paths),
                    "Optional. Full paths separated by semicolons. Empty matches any folder.")
        self._field(advanced, "Game-title expression", "title_pattern", profile.title_pattern,
                    r"Optional regex with a (?P<game>...) group. Empty uses automatic detection.")
        if any((profile.large_image, profile.application_id, profile.title_pattern, profile.executable_paths)):
            advanced.pack(fill="x")
        footer = ctk.CTkFrame(self.editor, fg_color="transparent")
        footer.grid(row=2, column=0, sticky="ew", pady=(18, 0))
        button(footer, "Save profile", self._save_current, True, width=136).pack(side="left")
        button(footer, "Remove", self._remove_profile, width=85).pack(side="right")
        self._update_preview()

    def _toggle_advanced(self, frame):
        if frame.winfo_manager():
            frame.pack_forget()
        else:
            frame.pack(fill="x", pady=(0, 10))

    def _draft_profile(self):
        profile = copy.deepcopy(self._profile())
        if profile is None:
            return None
        for key, variable in self.form_vars.items():
            value = variable.get()
            if key == "processes":
                value = [part.strip() for part in value.replace("\n", ",").split(",") if part.strip()]
            elif key == "executable_paths":
                value = [part.strip() for part in value.replace("\n", ";").split(";") if part.strip()]
            elif isinstance(value, str):
                value = value.strip()
            setattr(profile, key, value)
        return profile

    def _commit(self, settings):
        try:
            save_settings(settings, self.config_path)
            self.settings = settings
            self.engine.update_settings(settings)
            self._refresh_sidebar()
            self.feedback.configure(text="Saved. Changes apply automatically.", text_color=GREEN)
            return True
        except (ValueError, OSError) as exc:
            messagebox.showerror("Could not save", str(exc), parent=self)
            return False

    def _save_current(self):
        if self.current_view == "settings":
            return self._save_connection()
        draft = self._draft_profile()
        if draft is None:
            return True
        settings = clone(self.settings)
        settings.profiles = [draft if p.id == draft.id else p for p in settings.profiles]
        return self._commit(settings)

    def _can_leave(self):
        if self.current_view == "profile":
            changed = self._draft_profile() != self._profile()
        else:
            changed = self._connection_changed()
        if not changed:
            return True
        answer = messagebox.askyesnocancel("Unsaved changes", "Save your changes before continuing?", parent=self)
        return self._save_current() if answer else answer is not None

    def _select_profile(self, profile_id):
        if not self._can_leave():
            return
        self.current_id = profile_id
        self.current_view = "profile"
        self.feedback.configure(text="")
        self._render_editor()
        self._refresh_sidebar()

    def _choose_process(self):
        self._process_dialog(add_new=False)

    def _add_profile(self):
        if self._can_leave():
            self._process_dialog(add_new=True)

    def _process_dialog(self, add_new):
        dialog = ctk.CTkToplevel(self)
        dialog.title("Add emulator" if add_new else "Choose a running app")
        dialog.geometry("650x330")
        dialog.resizable(False, False)
        dialog.configure(fg_color=BG)
        dialog.transient(self)
        dialog.grab_set()
        label(dialog, "Choose your emulator", 23, bold=True).pack(anchor="w", padx=24, pady=(22, 6))
        label(dialog, "Only apps with a visible window are listed. You can also type a name.", 12, MUTED).pack(anchor="w", padx=24)
        running = available_processes()
        names = sorted({name for name, _ in running}, key=str.casefold)
        label(dialog, "Executable name", 12, bold=True).pack(anchor="w", padx=24, pady=(20, 5))
        process_entry = ctk.CTkComboBox(dialog, values=names or ["emulator.exe"], width=600, height=36,
                                       fg_color=INPUT, border_color=LINE, font=(FONT, 13), dropdown_font=(FONT, 12))
        process_entry.pack(padx=24, fill="x")
        preferred = next((n for n in names if any(term in n.lower() for term in ("kyty_emulator", "eden", "eglantine", "lich"))), None)
        if preferred:
            process_entry.set(preferred)
        name_entry = None
        if add_new:
            label(dialog, "Profile name", 12, bold=True).pack(anchor="w", padx=24, pady=(14, 5))
            name_entry = ctk.CTkEntry(dialog, height=36, fg_color=INPUT, border_color=LINE)
            name_entry.pack(padx=24, fill="x")
        def choose():
            process_name = process_entry.get().strip()
            if not process_name:
                return
            if add_new:
                profile = Profile(name=name_entry.get().strip() or Path(process_name).stem, processes=[process_name])
                settings = clone(self.settings)
                settings.profiles.append(profile)
                if not self._commit(settings):
                    return
                self.current_id = profile.id
                self.current_view = "profile"
                self._render_editor()
                self._refresh_sidebar()
            else:
                current = self.form_vars["processes"].get()
                names_now = [p.strip() for p in current.split(",") if p.strip()]
                if process_name.casefold() not in {p.casefold() for p in names_now}:
                    names_now.append(process_name)
                self.form_vars["processes"].set(", ".join(names_now))
            dialog.destroy()
        button(dialog, "Add emulator" if add_new else "Use executable", choose, True).pack(anchor="e", padx=24, pady=20)

    def _remove_profile(self):
        profile = self._profile()
        if profile and messagebox.askyesno("Remove profile", f"Remove the {profile.name} profile?", parent=self):
            settings = clone(self.settings)
            settings.profiles = [p for p in settings.profiles if p.id != profile.id]
            if self._commit(settings):
                self.current_id = settings.profiles[0].id if settings.profiles else None
                self._render_editor()
                self._refresh_sidebar()

    def _show_settings(self):
        if self.current_view == "settings" or not self._can_leave():
            return
        self.current_view = "settings"
        self._clear_editor()
        heading = ctk.CTkFrame(self.editor, fg_color="transparent")
        heading.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        label(heading, "Connect Discord", 26, bold=True).pack(anchor="w")
        label(heading, "One public ID. Then just play.", 12, MUTED).pack(anchor="w", pady=(4, 0))
        scroll = ctk.CTkScrollableFrame(self.editor, fg_color="transparent", corner_radius=0)
        scroll.grid(row=1, column=0, sticky="nsew")
        label(scroll, "Use your existing bot application, or create a new\napplication in the Discord Developer Portal. Copy the\nApplication ID from General Information.", 12, MUTED).pack(anchor="w", pady=(8, 12))
        button(scroll, "Open Developer Portal", lambda: webbrowser.open(PORTAL_URL)).pack(anchor="w")
        self.connection_id = tk.StringVar(value=self.settings.application_id)
        label(scroll, "Shared Application ID", 12, bold=True).pack(anchor="w", pady=(20, 5))
        ctk.CTkEntry(scroll, textvariable=self.connection_id, height=38, fg_color=INPUT, border_color=LINE,
                     placeholder_text="17–20 digit Application ID", font=(FONT, 14)).pack(fill="x")
        label(scroll, "This is public. No bot token or account password is needed.\nThe bot itself does not need to be running.", 11, MUTED).pack(anchor="w", pady=(6, 22))
        self.foreground_var = tk.BooleanVar(value=self.settings.prefer_foreground)
        self.tray_var = tk.BooleanVar(value=self.settings.minimize_to_tray)
        self.startup_var = tk.BooleanVar(value=startup.is_enabled())
        self.startup_initial = self.startup_var.get()
        for title, variable in (("Prefer the focused emulator", self.foreground_var),
                                ("Keep running in the tray when closed", self.tray_var),
                                ("Start with Windows", self.startup_var)):
            ctk.CTkCheckBox(scroll, text=title, variable=variable, font=(FONT, 12), fg_color=HOVER).pack(anchor="w", pady=(0, 16))
        label(scroll, "Scans every 2 seconds. Presence updates are spaced at\nleast 15 seconds apart. Closing an emulator clears\nits presence on the next scan.", 12, MUTED).pack(anchor="w", pady=(6, 20))
        label(scroll, "Your settings stay on this computer.", 12, bold=True).pack(anchor="w", pady=(8, 5))
        button(scroll, "Open settings & log folder", lambda: os.startfile(str(DATA_DIR))).pack(anchor="w", pady=(4, 0))
        label(scroll, "emulator-presence.log contains connection errors\nand the game titles this tool detected.", 11, MUTED).pack(anchor="w", pady=(6, 0))
        button(self.editor, "Save & connect", self._save_connection, True).grid(row=2, column=0, sticky="w", pady=(18, 0))
        self._refresh_sidebar()
        self._update_preview()

    def _connection_changed(self):
        return (self.connection_id.get().strip() != self.settings.application_id or
                self.foreground_var.get() != self.settings.prefer_foreground or
                self.tray_var.get() != self.settings.minimize_to_tray or
                self.startup_var.get() != self.startup_initial)

    def _save_connection(self):
        settings = clone(self.settings)
        settings.application_id = self.connection_id.get().strip()
        settings.prefer_foreground = self.foreground_var.get()
        settings.minimize_to_tray = self.tray_var.get()
        try:
            validate(settings)
        except ValueError as exc:
            messagebox.showerror("Check Application ID", str(exc), parent=self)
            return False
        if not self._commit(settings):
            return False
        try:
            if self.startup_var.get() != self.startup_initial:
                startup.set_enabled(self.startup_var.get())
                self.startup_initial = self.startup_var.get()
        except OSError as exc:
            messagebox.showerror("Could not change startup", f"Connection settings were saved. Windows startup could not be updated: {exc}", parent=self)
            return False
        self.feedback.configure(text="Saved. Watching your emulators.")
        return True

    def _update_preview(self):
        profile = self._profile()
        if self.current_view == "profile":
            profile = self._draft_profile()
        elif self.snapshot.active:
            profile = next((p for p in self.settings.profiles if p.id == self.snapshot.active.profile_id), profile)
        if profile is None:
            self.preview_name.configure(text="Your next emulator")
            self.preview_details.configure(text="Add a profile to get started")
            self.preview_state.configure(text="")
            self.preview_elapsed.configure(text="")
            self._show_artwork(Artwork("idle"))
            return
        active = self.snapshot.active if self.snapshot.active and self.snapshot.active.profile_id == profile.id else None
        if active is None:
            active = next((app for app in self.snapshot.found if app.profile_id == profile.id), None)
        app = active or RunningApp(profile.id, 0, (profile.processes or ["emulator.exe"])[0], 0, game="Game title")
        if profile.game_override:
            app = RunningApp(app.profile_id, app.pid, app.process_name, app.created,
                             app.window_title, profile.game_override, app.foreground)
        current_game = self.snapshot.active and self.snapshot.active.profile_id == profile.id and self.snapshot.active.game == app.game
        artwork = self.snapshot.artwork if current_game else None
        if profile.large_image:
            artwork = Artwork("manual", url=profile.large_image)
        elif not profile.auto_artwork:
            artwork = Artwork("disabled")
        try:
            activity = build_activity(profile, app, self.snapshot.started or int(time.time()), artwork.url if artwork else "")
        except (ValueError, KeyError, IndexError, AttributeError):
            self.preview_kind.configure(text="Finish your text template to preview")
            return
        live = self.snapshot.status == "Live on Discord" and self.snapshot.active and self.snapshot.active.profile_id == profile.id
        self.preview_kind.configure(text="Published activity" if live else ("Detected game · preview" if active else "Profile preview"))
        shown_name = self.snapshot.published_name if live and self.snapshot.published_name else activity.get("name", profile.name)
        self.preview_name.configure(text=shown_name)
        self.preview_details.configure(text=activity.get("details", ""))
        self.preview_state.configure(text=activity.get("state", ""))
        seconds = max(0, int(time.time()) - (self.snapshot.started if active and self.snapshot.started else int(time.time())))
        hours, remainder = divmod(seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        elapsed = f"{hours:02}:{minutes:02}:{seconds:02}" if hours else f"{minutes:02}:{seconds:02}"
        self.preview_elapsed.configure(text=f"{elapsed} elapsed" if profile.show_elapsed else "")
        self._show_artwork(artwork or Artwork("idle"))

    def _show_artwork(self, artwork):
        messages = {"idle": "Waiting for a detected game", "searching": "Searching for game cover…",
                    "found": "Game cover from Wikipedia", "not_found": "No close cover match found",
                    "unavailable": "Cover search unavailable; retrying later", "disabled": "Automatic artwork is off",
                    "manual": "Using your image override"}
        self.cover_status.configure(text=messages.get(artwork.status, ""), text_color=GREEN if artwork.status == "found" else MUTED)
        key = (artwork.status, artwork.local_path)
        if key == self.cover_key:
            return
        self.cover_key = key
        self.cover_image = None
        if artwork.local_path:
            try:
                with Image.open(artwork.local_path) as original:
                    preview = original.convert("RGB")
                preview.thumbnail((72, 96), Image.Resampling.LANCZOS)
                self.cover_image = ctk.CTkImage(light_image=preview, dark_image=preview, size=preview.size)
            except (OSError, ValueError):
                logging.exception("Could not display cover preview")
        self.preview_icon.configure(image=self.cover_image, text="" if self.cover_image else "▶")

    def _refresh_artwork(self):
        if self.snapshot.active:
            self.engine.artwork.refresh(self.snapshot.active.game)
            self.feedback.configure(text="Refreshing the active game’s artwork.", text_color=GREEN)

    def _toggle_pause(self):
        paused = not self.engine.paused
        self.engine.set_paused(paused)
        self.pause_button.configure(text="Resume presence" if paused else "Pause presence")

    def _build_tray(self):
        try:
            import pystray
            self.tray = pystray.Icon("emulator-presence", icon_image(), "Emulator Presence",
                                      pystray.Menu(
                                          pystray.MenuItem("Open Emulator Presence", lambda *_: self.commands.put("show"), default=True),
                                          pystray.MenuItem("Pause / resume", lambda *_: self.commands.put("pause")),
                                          pystray.MenuItem("Quit", lambda *_: self.commands.put("quit")),
                                      ))
            threading.Thread(target=self.tray.run, name="presence-tray", daemon=True).start()
        except Exception:
            self.tray = None
            logging.exception("Tray unavailable")

    def _show(self):
        self.deiconify()
        self.lift()
        self.focus_force()

    def _close_window(self):
        if self.settings.minimize_to_tray and self.tray:
            if self._can_leave():
                self.withdraw()
        else:
            self._quit()

    def _quit(self):
        if self.quitting or not self._can_leave():
            return
        self.quitting = True
        self.engine.stop()
        self.status_label.configure(text="●  Clearing presence…")
        self._wait_for_quit()

    def _wait_for_quit(self):
        if self.engine.thread and self.engine.thread.is_alive():
            self.after(100, self._wait_for_quit)
            return
        if self.tray:
            self.tray.stop()
        self.destroy()

    def _tick(self):
        if self.quitting:
            return
        try:
            while True:
                command = self.commands.get_nowait()
                if command == "show":
                    self._show()
                elif command == "pause":
                    self._toggle_pause()
                elif command == "quit":
                    self._quit()
        except queue.Empty:
            pass
        if self.show_event:
            import ctypes
            from ctypes import wintypes
            kernel = ctypes.WinDLL("kernel32")
            kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
            if kernel.WaitForSingleObject(self.show_event, 0) == 0:
                self._show()
        updated = False
        try:
            while True:
                self.snapshot = self.engine.events.get_nowait()
                updated = True
        except queue.Empty:
            pass
        if updated:
            status = self.snapshot.status
            color = GREEN if status == "Live on Discord" else (AMBER if status in ("Setup needed", "Discord unavailable", "Monitor error") else ACCENT)
            self.status_label.configure(text=f"●  {status}", text_color=color)
            self.status_message.configure(text=self.snapshot.message)
            active = self.snapshot.active
            profile = next((p for p in self.settings.profiles if active and p.id == active.profile_id), None)
            self.detected_name.configure(text=profile.name if profile else "No enabled emulator running")
            self.detected_process.configure(text=f"{active.process_name}\nProcess {active.pid}" if active else "Watching in the background")
            self.detected_game.configure(text=active.game if active else "")
            self._refresh_sidebar()
        self._update_preview()
        self.after(300, self._tick)
