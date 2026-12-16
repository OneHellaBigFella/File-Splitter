# /// script
# requires-python = ">=3.10"
# dependencies = ["pypdf[crypto]>=5", "python-docx>=1.1"]
# ///
"""A small window for the file splitter."""

import os
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from splitter import DEFAULT_PARTS, SUPPORTED, PasswordRequired, SplitError, split_file


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.results: queue.Queue = queue.Queue()
        self.file = tk.StringVar()
        self.mode = tk.StringVar(value="parts")
        self.parts = tk.StringVar(value=str(DEFAULT_PARTS))
        self.pages = tk.StringVar(value="50")
        self.status = tk.StringVar(value="Choose a file to split.")

        root.title("File Splitter")
        root.resizable(False, False)
        frame = ttk.Frame(root, padding=16)
        frame.grid()

        ttk.Entry(frame, textvariable=self.file, width=55).grid(row=0, column=0, columnspan=2, sticky="we")
        ttk.Button(frame, text="Browse...", command=self.browse).grid(row=0, column=2, padx=(8, 0))

        ttk.Radiobutton(frame, text="Number of parts", variable=self.mode,
                        value="parts").grid(row=1, column=0, sticky="w", pady=(12, 0))
        ttk.Spinbox(frame, from_=2, to=999, textvariable=self.parts,
                    width=6).grid(row=1, column=1, sticky="w", pady=(12, 0))
        ttk.Radiobutton(frame, text="Pages per part (PDF only)", variable=self.mode,
                        value="pages").grid(row=2, column=0, sticky="w")
        ttk.Spinbox(frame, from_=1, to=99999, textvariable=self.pages,
                    width=6).grid(row=2, column=1, sticky="w")

        ttk.Radiobutton(frame, text="By chapter (PDF textbooks)", variable=self.mode,
                        value="chapters").grid(row=3, column=0, sticky="w")

        self.button = ttk.Button(frame, text="Split", command=self.start)
        self.button.grid(row=4, column=0, columnspan=3, pady=12)
        ttk.Label(frame, textvariable=self.status, wraplength=430).grid(row=5, column=0, columnspan=3)

    def browse(self):
        pattern = " ".join(f"*{suffix}" for suffix in sorted(SUPPORTED))
        chosen = filedialog.askopenfilename(filetypes=[("Supported files", pattern), ("All files", "*.*")])
        if chosen:
            self.file.set(str(Path(chosen)))
            self.status.set("Ready.")

    def start(self, password=None):
        source = self.file.get().strip().strip('"')
        if not source:
            messagebox.showinfo("File Splitter", "Choose a file first.")
            return
        try:
            if self.mode.get() == "chapters":
                options = {"chapters": True}
            elif self.mode.get() == "pages":
                options = {"pages_per_part": int(self.pages.get())}
            else:
                options = {"parts": int(self.parts.get())}
        except ValueError:
            messagebox.showerror("File Splitter", "Enter a whole number.")
            return

        self.button.state(["disabled"])
        self.status.set("Splitting...")
        threading.Thread(target=self.work, args=(source, password, options), daemon=True).start()
        self.root.after(100, self.check)

    def work(self, source, password, options):
        notes = []
        try:
            paths = split_file(source, password=password, warn=notes.append, **options)
            self.results.put(("done", paths, notes))
        except PasswordRequired as error:
            self.results.put(("password", error, notes))
        except SplitError as error:
            self.results.put(("error", error, notes))

    def check(self):
        try:
            kind, value, notes = self.results.get_nowait()
        except queue.Empty:
            self.root.after(100, self.check)
            return

        self.button.state(["!disabled"])
        if kind == "password":
            password = simpledialog.askstring("Password", f"{value}\nPassword:", show="*", parent=self.root)
            if password:
                self.start(password)
            else:
                self.status.set("Cancelled.")
        elif kind == "error":
            self.status.set(str(value))
            messagebox.showerror("File Splitter", str(value))
        else:
            folder = value[0].parent
            self.status.set(" ".join(notes + [f"Created {len(value)} files in {folder}"]))
            if hasattr(os, "startfile"):
                os.startfile(folder)


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
