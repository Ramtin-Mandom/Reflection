"""Small shared widgets for scrollable content and responsive controls."""
import tkinter as tk
from tkinter import ttk


class ScrollPage:
    """A canvas holding one classic frame, with a themed vertical scrollbar. Put content in `.body`."""

    def __init__(self, parent, theme, role="background", max_width=None):
        self.theme = theme
        self.max_width = max_width
        self.outer = theme.frame(parent, role)
        self.canvas = tk.Canvas(self.outer, highlightthickness=0, bd=0)
        theme.paint(self.canvas, bg=role)
        self.bar = ttk.Scrollbar(self.outer, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self._on_scroll)
        self.body = theme.frame(self.canvas, role)
        # A definite width from the start: with its natural width, labels that wrap to it would change it again and again.
        self._win = self.canvas.create_window(0, 0, window=self.body, anchor="nw", width=max_width or theme.s(480))
        self.canvas.pack(side="left", fill="both", expand=True)
        self.body.bind("<Configure>", self._on_body)
        self.canvas.bind("<Configure>", self._on_canvas)
        self._bar_shown = False
        self.outer.scroll_page = self
        top = parent.winfo_toplevel()
        if not getattr(top, "_routes_scroll_wheel", False):
            top.bind("<MouseWheel>", self._route_wheel, add="+")
            top._routes_scroll_wheel = True

    def _on_scroll(self, first, last):
        self.bar.set(first, last)
        need = not (float(first) <= 0.0 and float(last) >= 1.0)
        if need != self._bar_shown:
            self._bar_shown = need
            if need:
                self.bar.pack(side="right", fill="y", before=self.canvas)
            else:
                self.bar.pack_forget()

    def _on_body(self, _event):
        self.canvas.configure(scrollregion=(0, 0, self.body.winfo_reqwidth(), self.body.winfo_reqheight()))

    def _on_canvas(self, event):
        width = event.width
        x = 0
        if self.max_width and width > self.max_width:
            x = (width - self.max_width) // 2
            width = self.max_width
        self.canvas.coords(self._win, x, 0)
        self.canvas.itemconfigure(self._win, width=width)

    @staticmethod
    def _route_wheel(event):
        widget = event.widget.winfo_containing(event.x_root, event.y_root)
        while widget is not None:
            page = getattr(widget, "scroll_page", None)
            if page is not None and page._bar_shown:
                page.canvas.yview_scroll(int(-event.delta / 120), "units")
                return "break"
            widget = widget.master
        return None

    def to_top(self):
        self.canvas.yview_moveto(0)


def flow_buttons(parent, widgets, gap):
    """Keep actions in order and wrap to additional rows as needed."""
    last = None

    def reflow(event=None):
        nonlocal last
        width = event.width if event is not None else parent.winfo_width()
        if width <= 1:
            width = sum(w.winfo_reqwidth() + gap for w in widgets)
        sizes = tuple(w.winfo_reqwidth() for w in widgets)
        height = max(w.winfo_reqheight() for w in widgets)
        if last == (width, sizes, height):
            return
        last = width, sizes, height
        row = used = 0
        for widget, needed in zip(widgets, sizes):
            if used and used + needed > width:
                row, used = row + 1, 0
            widget.place(x=used, y=row * (height + gap))
            used += needed + gap
        parent.configure(height=(row + 1) * (height + gap) - gap)

    parent.bind("<Configure>", reflow)
    reflow()


class WrapLabel(ttk.Label):
    """A label that wraps to its current width."""

    def __init__(self, parent, **kw):
        super().__init__(parent, **kw)
        self._last = 0
        self.bind("<Configure>", self._wrap)

    def _wrap(self, event):
        if abs(event.width - self._last) > 4:
            self._last = event.width
            self.configure(wraplength=max(40, event.width - 4))


class Tooltip:
    """Shows a widget's text in a small popup while the pointer rests on it (for icon-only buttons, whose
    text stays their accessible name). `text` is read when shown, so it follows state changes."""

    def __init__(self, widget, text=None, delay=500):
        self.widget, self.text, self.delay = widget, text, delay
        self._job = self._tip = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _schedule(self, _event=None):
        self._hide()
        self._job = self.widget.after(self.delay, self._show)

    def _show(self):
        self._job = None
        text = self.text() if callable(self.text) else (self.text or str(self.widget.cget("text")))
        if not text or not self.widget.winfo_ismapped():
            return
        self._tip = tk.Toplevel(self.widget)
        self._tip.wm_overrideredirect(True)
        x = self.widget.winfo_rootx()
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 4
        self._tip.wm_geometry(f"+{x}+{y}")
        ttk.Label(self._tip, text=text, relief="solid", borderwidth=1, padding=(6, 3)).pack()

    def _hide(self, _event=None):
        if self._job:
            self.widget.after_cancel(self._job)
            self._job = None
        if self._tip is not None:
            self._tip.destroy()
            self._tip = None


def clear(frame):
    for child in frame.winfo_children():
        child.destroy()
