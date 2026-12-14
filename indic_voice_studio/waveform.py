import tkinter as tk

import numpy as np


class Waveform(tk.Canvas):
    def __init__(self, parent, *, height=78, on_selection=None):
        super().__init__(parent, height=height, background="#101724",
                         highlightthickness=1, highlightbackground="#2e4057", relief="flat")
        self.on_selection = on_selection
        self.duration = 0.0
        self.peaks = []
        self.start = 0.0
        self.end = 1.0
        self.drag_start = True
        self.bind("<Configure>", lambda _event: self.draw())
        if on_selection:
            self.bind("<Button-1>", self.begin_drag)
            self.bind("<B1-Motion>", self.drag)

    def set_audio(self, audio=None, rate=1):
        self.duration = len(audio) / rate if audio is not None else 0.0
        self.peaks = [float(np.abs(part).max()) for part in np.array_split(audio, min(180, len(audio)))] if self.duration else []
        self.reset()

    def reset(self):
        self.start, self.end = 0.0, 1.0
        self.selection_changed()

    def selection_changed(self):
        self.draw()
        if self.on_selection:
            self.on_selection(self.start * self.duration, self.end * self.duration)

    def begin_drag(self, event):
        position = self.position(event.x)
        self.drag_start = abs(position - self.start) <= abs(position - self.end)
        self.drag(event)

    def position(self, x):
        return (x - 12) / max(1, self.winfo_width() - 24)

    def drag(self, event):
        if not self.duration:
            return
        position = self.position(event.x)
        minimum = min(0.25 / self.duration, 1.0)
        if self.drag_start:
            self.start = max(0.0, min(position, self.end - minimum))
        else:
            self.end = min(1.0, max(position, self.start + minimum))
        self.selection_changed()

    def draw(self):
        self.delete("all")
        width, height = self.winfo_width(), self.winfo_height()
        if width < 30 or height < 20:
            return
        span, middle = width - 24, height / 2
        self.create_line(12, middle, width - 12, middle, fill="#2e4057")
        if not self.peaks:
            return
        if self.on_selection:
            self.create_rectangle(12 + self.start * span, 8, 12 + self.end * span, height - 8,
                                  fill="#1c3842", outline="")
        scale = (middle - 10) / max(0.05, max(self.peaks))
        for index, peak in enumerate(self.peaks):
            fraction = index / max(1, len(self.peaks) - 1)
            x = 12 + fraction * span
            amplitude = max(1, peak * scale)
            color = "#80e4cb" if self.start <= fraction <= self.end else "#51647a"
            self.create_line(x, middle - amplitude, x, middle + amplitude, fill=color)
        if self.on_selection:
            for fraction in (self.start, self.end):
                x = 12 + fraction * span
                self.create_line(x, 8, x, height - 8, fill="#c4fff0", width=3)
