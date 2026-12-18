"""
QR code generator - Tk frontend.

Window is 420 x 640 with two tabs:
    create: message box, live preview (cached), name box + save button
    saved:  list of saved QR codes with a preview of the selected one
"""

import base64
import json
import os
import sys
import tkinter as tk
from tkinter import messagebox, ttk

if getattr(sys, "frozen", False):  # packaged with PyInstaller
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(BASE_DIR, "Backend"))

import drawqr  # noqa: E402
import encode  # noqa: E402
import values  # noqa: E402

WINDOW_SIZE = "420x640"
ASSETS_DIR = os.path.join(BASE_DIR, "Assets")
OUTPUT_DIR = os.path.join(BASE_DIR, "Output")
MANIFEST_PATH = os.path.join(OUTPUT_DIR, "manifest.json")
PREVIEW_DELAY_MS = 400
SAVE_FIT = 800
SAVE_MIN_SCALE = 4
INVALID_NAME_CHARS = '<>:"\\/?*|'
MAX_NAME_LENGTH = 250
PLACEHOLDER_COLOR = "grey50"
IMAGE_BG = "white"
FULLSCREEN_MARGIN = 40


# ---------------------------------------------------------------- backend glue

def build_qr_data(message):
    """Validate ASCII input and return (version, bits) for `message`."""
    if not message.isascii():
        raise ValueError("Only ASCII characters are supported.")
    bits = encode.generate_qr_bits(message)
    codeword_count = len(encode.encode(message)) // 8
    version = values.version_codewords.index(codeword_count)
    return version, bits


def render_qr_png(version, bits, fit, min_scale=1):
    """Render PNG bytes from an already-computed (version, bits) pair."""
    return drawqr.render_png(version, bits, fit, min_scale)


def photo_from_png(png_bytes):
    return tk.PhotoImage(data=base64.b64encode(png_bytes))


def png_path(name):
    return os.path.join(OUTPUT_DIR, f"{name}.png")


def load_manifest():
    """Return {name: message} from Output/manifest.json, or {} if absent/corrupt."""
    if not os.path.isfile(MANIFEST_PATH):
        return {}
    try:
        with open(MANIFEST_PATH, "r", encoding="utf-8") as file:
            data = json.load(file)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_manifest_entry(name, message):
    """Record `name -> message` in Output/manifest.json."""
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    manifest = load_manifest()
    manifest[name] = message
    temp_path = MANIFEST_PATH + ".tmp"
    with open(temp_path, "w", encoding="utf-8") as file:
        json.dump(manifest, file, ensure_ascii=False, indent=2)
    os.replace(temp_path, MANIFEST_PATH)


def validate_name(name):
    """Return an error string, or None if the name is usable."""
    if not name:
        return "Enter a name for the QR code."
    if len(name) > MAX_NAME_LENGTH:
        return f"Name cannot be longer than {MAX_NAME_LENGTH} characters."
    if name.startswith("."):
        return "Name cannot start with a dot."
    if any(char in name for char in INVALID_NAME_CHARS):
        return f"Name cannot contain any of: {INVALID_NAME_CHARS}"
    if os.path.exists(png_path(name)):
        return "A file with that name already exists."
    return None


def inner_size(frame):
    """Largest square (in pixels) that fits inside a frame, minus its border."""
    frame.update_idletasks()
    return max(min(frame.winfo_width(), frame.winfo_height()) - 4, 50)


def screen_fit(widget):
    """Largest square (in pixels) that fits on the screen, leaving a small margin."""
    return min(widget.winfo_screenwidth(), widget.winfo_screenheight()) - FULLSCREEN_MARGIN


def fit_photo(photo, box):
    """Scale an existing image by a whole factor so it fits inside box x box."""
    largest = max(photo.width(), photo.height())
    if largest > box:
        return photo.subsample(-(-largest // box))
    return photo.zoom(max(1, box // largest))


def show_fullscreen(parent, photo):
    """Show `photo` centered on a white full-screen window. Esc, click, or any key closes."""
    window = tk.Toplevel(parent, bg=IMAGE_BG)
    window.title("QR code")
    width, height = window.winfo_screenwidth(), window.winfo_screenheight()
    window.geometry(f"{width}x{height}+0+0")
    window.attributes("-fullscreen", True)

    label = tk.Label(window, image=photo, bg=IMAGE_BG)
    label.image = photo
    label.pack(expand=True)

    for sequence in ("<Escape>", "<Button-1>", "<Key>"):
        window.bind(sequence, lambda _event: window.destroy())
    window.focus_force()
    return window


# ---------------------------------------------------------------------- widgets

class PlaceholderEntry(tk.Entry):
    """Entry that shows grey hint text while empty and unfocused."""

    def __init__(self, master, placeholder, **kwargs):
        super().__init__(master, **kwargs)
        self._placeholder = placeholder
        self._normal_color = self.cget("fg")
        self._showing = False
        self.bind("<FocusIn>", self._hide_placeholder)
        self.bind("<FocusOut>", self._show_placeholder)
        self._show_placeholder()

    def _show_placeholder(self, _event=None):
        if not super().get():
            self.insert(0, self._placeholder)
            self.config(fg=PLACEHOLDER_COLOR)
            self._showing = True

    def _hide_placeholder(self, _event=None):
        if self._showing:
            self.delete(0, tk.END)
            self.config(fg=self._normal_color)
            self._showing = False

    def get(self):
        return "" if self._showing else super().get()


class ImagePane(tk.Frame):
    """Bordered white box that shows one image, or placeholder/error text."""

    def __init__(self, master, placeholder, on_click=None):
        super().__init__(master, relief="solid", bd=1, bg=IMAGE_BG)
        self._placeholder = placeholder
        self._on_click = on_click
        self._photo = None
        self.pack_propagate(False)
        self.label = tk.Label(self, bg=IMAGE_BG, wraplength=260)
        self.label.pack(expand=True)
        for widget in (self, self.label):
            widget.bind("<Button-1>", self._clicked)
        self.clear()

    def _clicked(self, _event):
        if self._photo is not None and self._on_click:
            self._on_click()

    def _set_cursor(self):
        clickable = self._photo is not None and self._on_click
        for widget in (self, self.label):
            widget.config(cursor="hand2" if clickable else "")

    def show_text(self, text):
        self._photo = None
        self.label.config(image="", text=text)
        self._set_cursor()

    def clear(self):
        self.show_text(self._placeholder)

    def show_photo(self, photo):
        self._photo = photo
        self.label.config(image=photo, text="")
        self._set_cursor()

    def fit_size(self):
        return inner_size(self)


# ------------------------------------------------------------------- create tab

class CreateTab(ttk.Frame):
    def __init__(self, master, on_saved):
        super().__init__(master, padding=10)
        self._on_saved = on_saved
        self._preview_job = None
        self._previewed = ""
        self._cache = None  # (message, version, bits)

        header = tk.Frame(self)
        header.pack(fill="x")
        tk.Label(header, text="Message:", anchor="w").pack(side="left")

        self.message_box = tk.Text(self, height=3, wrap="word", relief="solid", bd=1)
        self.message_box.pack(fill="x", pady=(2, 10))
        for event in ("<KeyRelease>", "<<Paste>>", "<<Cut>>"):
            self.message_box.bind(event, self._schedule_preview)
        tk.Button(self, text="Enlarge", command=self._enlarge).pack(fill="x", pady=(0, 8))

        self.preview = ImagePane(self, "( Preview )", on_click=self._enlarge)
        self.preview.pack(fill="both", expand=True)

        bottom = tk.Frame(self)
        bottom.pack(fill="x", pady=(10, 0))
        self.name_box = PlaceholderEntry(bottom, "Set a name", relief="solid", bd=1)
        self.name_box.pack(side="left", fill="x", expand=True, ipady=4)
        self.name_box.bind("<Return>", lambda _e: self._save())
        tk.Button(bottom, text="Save", command=self._save).pack(side="left", padx=(6, 0))

    def _message(self):
        return self.message_box.get("1.0", "end-1c")

    def _get_encoded(self, message):
        """Return cached (version, bits) for `message`, encoding only on a miss."""
        if self._cache is not None and self._cache[0] == message:
            return self._cache[1], self._cache[2]
        version, bits = build_qr_data(message)
        self._cache = (message, version, bits)
        return version, bits

    def _schedule_preview(self, _event=None):
        if self._preview_job is not None:
            self.after_cancel(self._preview_job)
        self._preview_job = self.after(PREVIEW_DELAY_MS, self._update_preview)

    def _update_preview(self):
        self._preview_job = None
        message = self._message()
        if message == self._previewed:
            return
        self._previewed = message

        if not message:
            self._cache = None
            self.preview.clear()
            return
        try:
            version, bits = self._get_encoded(message)
            png = render_qr_png(version, bits, self.preview.fit_size())
            self.preview.show_photo(photo_from_png(png))
        except ValueError as error:
            self._cache = None
            self.preview.show_text(str(error))

    def _enlarge(self):
        message = self._message()
        if not message:
            return
        try:
            version, bits = self._get_encoded(message)
            png = render_qr_png(version, bits, screen_fit(self))
        except ValueError as error:
            messagebox.showerror("Cannot enlarge", str(error))
            return
        show_fullscreen(self, photo_from_png(png))

    def _save(self):
        message = self._message()
        if not message:
            messagebox.showerror("Cannot save", "Message is empty.")
            return

        name = self.name_box.get().strip()
        error = validate_name(name)
        if error:
            messagebox.showerror("Cannot save", error)
            return

        try:
            version, bits = self._get_encoded(message)
            png = render_qr_png(version, bits, SAVE_FIT, SAVE_MIN_SCALE)
            os.makedirs(OUTPUT_DIR, exist_ok=True)
            with open(png_path(name), "xb") as file:
                file.write(png)
            save_manifest_entry(name, message)
        except (ValueError, OSError) as error:
            messagebox.showerror("Cannot save", str(error))
            return

        messagebox.showinfo("Saved", f"Saved as {name}.png")
        self._on_saved()


# -------------------------------------------------------------------- saved tab

class SavedTab(ttk.Frame):
    def __init__(self, master):
        super().__init__(master, padding=10)
        self._manifest = {}

        list_frame = tk.Frame(self)
        list_frame.pack(fill="x")
        scrollbar = tk.Scrollbar(list_frame)
        scrollbar.pack(side="right", fill="y")
        self.listbox = tk.Listbox(
            list_frame, height=8, relief="solid", bd=1,
            exportselection=False, yscrollcommand=scrollbar.set,
        )
        self.listbox.pack(side="left", fill="x", expand=True)
        scrollbar.config(command=self.listbox.yview)
        self.listbox.bind("<<ListboxSelect>>", self._show_selected)

        tk.Button(self, text="Enlarge", command=self._enlarge).pack(fill="x", pady=(8, 0))

        self.viewer = ImagePane(self, "( Select a file )", on_click=self._enlarge)
        self.viewer.pack(fill="both", expand=True, pady=(10, 0))

    def refresh(self):
        self._manifest = load_manifest()
        self.listbox.delete(0, tk.END)
        if os.path.isdir(OUTPUT_DIR):
            for filename in sorted(os.listdir(OUTPUT_DIR)):
                name, extension = os.path.splitext(filename)
                if extension.lower() == ".png" and not filename.startswith("."):
                    self.listbox.insert(tk.END, name)
        self.viewer.clear()

    def _load_selected(self, fit):
        """
        Return the selected code as a PhotoImage fitted to `fit` pixels.

        Entries recorded in Output/manifest.json are redrawn crisply from their
        message; external/unindexed PNGs fall back to integer scaling.
        """
        selection = self.listbox.curselection()
        if not selection:
            return None
        name = self.listbox.get(selection[0])
        try:
            message = self._manifest.get(name)
            if isinstance(message, str) and message:
                version, bits = build_qr_data(message)
                return photo_from_png(render_qr_png(version, bits, fit))
            with open(png_path(name), "rb") as file:
                data = file.read()
            return fit_photo(photo_from_png(data), fit)
        except (OSError, ValueError, tk.TclError):
            return None

    def _show_selected(self, _event=None):
        if not self.listbox.curselection():
            return
        photo = self._load_selected(self.viewer.fit_size())
        if photo is None:
            self.viewer.show_text("Could not open this file.")
        else:
            self.viewer.show_photo(photo)

    def _enlarge(self):
        if not self.listbox.curselection():
            return
        photo = self._load_selected(screen_fit(self))
        if photo is None:
            messagebox.showerror("Cannot enlarge", "Could not open this file.")
            return
        show_fullscreen(self, photo)


# -------------------------------------------------------------------------- app

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("MySQR")
        icon_path = os.path.join(ASSETS_DIR, "icon.png")
        if os.path.isfile(icon_path):
            try:
                self.iconphoto(True, tk.PhotoImage(file=icon_path))
            except tk.TclError:
                pass
        self.geometry(WINDOW_SIZE)
        self.resizable(False, False)

        self.tabs = ttk.Notebook(self)
        self.tabs.pack(fill="both", expand=True, padx=6, pady=6)

        self.saved_tab = SavedTab(self.tabs)
        self.create_tab = CreateTab(self.tabs, on_saved=self.saved_tab.refresh)
        self.tabs.add(self.create_tab, text="Create")
        self.tabs.add(self.saved_tab, text="Saved")
        self.tabs.bind("<<NotebookTabChanged>>", self._on_tab_changed)

    def _on_tab_changed(self, _event=None):
        if self.tabs.select() == str(self.saved_tab):
            self.saved_tab.refresh()


if __name__ == "__main__":
    App().mainloop()