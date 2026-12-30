"""The tree on the Contexts page: where a context stands, how it may be used, and placing the contexts of an earlier version."""
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from app import tree_repo
from app.ui.widgets import WrapLabel

USE_LABELS = {"auto": "Automatically", "manual": "Only when I select it", "excluded": "Never automatically, and keep its notes out"}
TOP = "Top level"
UNPLACED = "Not placed (by hand only)"


def in_order(tree):
    """Every node, each one right after its parent; the starting sections in their own order, unplaced contexts last."""
    seeds = {key: n for n, (key, _, _) in enumerate(tree_repo.SEEDS)}
    out = []

    def add(nodes):
        for n in sorted(nodes, key=lambda n: (not n.placed, seeds.get(n.seed, len(seeds)), n.name.lower())):
            out.append(n)
            add(tree_repo.children(tree, n.id))
    add([n for n in tree.values() if n.parent is None])
    return out


class PlaceForm:
    """Description, place and use of the open context. `save` is called by the page's Save and may raise."""

    def __init__(self, parent, page, node, tree):
        self.page, self.ctl, self.node = page, page.ctl, node
        t = page.theme
        ttk.Label(parent, text="What belongs here (the sub-agent may see this)", style="Panel.Muted.TLabel").pack(anchor="w", pady=(t.s(8), 0))
        self.description = ttk.Entry(parent, font=t.fonts["label"])
        self.description.insert(0, node.description)
        self.description.pack(fill="x")
        row = t.frame(parent, "panel")
        row.pack(fill="x", pady=(t.s(8), 0))
        ttk.Label(row, text="Place", style="Panel.Muted.TLabel").pack(side="left")
        below = {node.id, *tree_repo.below(tree, node.id)}
        options = [n for n in in_order(tree) if n.placed and n.id not in below]
        self.places = {TOP: None, **{f"Under {n.label}": n.id for n in options}}
        first = next(k for k, v in self.places.items() if v == node.parent) if node.placed else UNPLACED
        self.place = tk.StringVar(value=first)
        button = ttk.Menubutton(row, textvariable=self.place, style="Menubutton.TMenubutton")
        menu = t.menu(button)
        button.configure(menu=menu)
        for label in ([] if node.placed else [UNPLACED]) + list(self.places):
            menu.add_radiobutton(label=label, value=label, variable=self.place)
        button.pack(side="left", padx=(t.s(8), 0))
        if node.placed:
            ttk.Button(row, text="New context inside…", style="Panel.Link.TButton", command=self._child).pack(side="right")
        self.use = tk.StringVar(value=node.own_use)
        ttk.Label(parent, text="Use in conversations", style="Panel.Muted.TLabel").pack(anchor="w", pady=(t.s(8), 0))
        for value, label in USE_LABELS.items():
            ttk.Radiobutton(parent, text=label, value=value, variable=self.use, style="Panel.TRadiobutton").pack(anchor="w")
        if node.use != node.own_use:
            WrapLabel(parent, style="Panel.Muted.TLabel", text=f"A context above it is set to “{USE_LABELS[node.use].lower()}”, which "
                      "holds for this one too.").pack(fill="x")
        self.pinned, self.together = tk.BooleanVar(value=node.pinned), tk.BooleanVar(value=node.keep_together)
        checks = t.frame(parent, "panel")
        checks.pack(fill="x", pady=(t.s(4), 0))
        ttk.Checkbutton(checks, text="Pin to the top of the menu", variable=self.pinned, style="Panel.TCheckbutton").pack(side="left")
        ttk.Checkbutton(checks, text="Never suggest splitting it", variable=self.together, style="Panel.TCheckbutton").pack(
            side="left", padx=(t.s(12), 0))

        if node.placed and node.use != "excluded":
            asked = tk.BooleanVar(value=self.ctl.organize_asked(node.id))
            ttk.Checkbutton(parent, text="Offer a look at its organization at the next End session", variable=asked, style="Panel.TCheckbutton",
                            command=lambda: self.ctl.ask_organize(node.id, asked.get())).pack(anchor="w")
            self.asked = asked

    def save(self):
        n, place = self.node, self.place.get()
        values = (self.description.get().strip(), self.use.get(), self.pinned.get(), self.together.get())
        if place == UNPLACED:
            if values != (n.description, n.own_use, n.pinned, n.keep_together):
                raise ValueError("choose a place for this context first")
            return
        parent = self.places[place]
        if n.placed and (parent, *values) == (n.parent, n.description, n.own_use, n.pinned, n.keep_together):
            return
        use = values[1] if n.placed or values[1] != "manual" else "auto"          # placing it is what makes it available
        self.node = self.ctl.place_context(n.id, parent, description=values[0], use=use, pinned=values[2], keep_together=values[3],
                                           expected_version=n.version)

    def _child(self):
        name = simpledialog.askstring("New context", f"Name of the new context inside “{self.node.name}”:", parent=self.page.frame)
        if not name:
            return
        try:
            cid = self.ctl.add_child_context(self.node.id, name)
        except ValueError as e:
            self.page.app.announce(str(e))
            return
        self.page.app.announce("Context created")
        self.page.refresh(select=cid)


class MappingCard:
    """Asks where the contexts of an earlier version belong. Everything stays on this computer and nothing is guessed."""

    def __init__(self, page, nodes):
        self.page, self.ctl = page, page.ctl
        t = page.theme
        card = page._card("panel")
        inner = t.frame(card, "panel")
        inner.pack(fill="x", padx=t.s(12), pady=t.s(10))
        ttk.Label(inner, text="Set up automatic background", style="Panel.Heading.TLabel").pack(anchor="w")
        missing = self.ctl.missing_seeds()
        WrapLabel(inner, style="Panel.TLabel", text=(
            "Reflection can now find fitting contexts by itself, starting from ten broad ones such as Family, Education and Career. "
            "Say where the contexts you already have belong. Their names, text, history and goals stay as they are. What you leave "
            "alone is only used when you select it. This happens on this computer; nothing is sent.")).pack(fill="x", pady=(t.s(4), t.s(6)))
        self.choices = []
        labels = {"Leave it as it is": None, "A top-level context of its own": ("own", "")}
        labels |= {f"It is my “{name}”": ("root", key) for key, name in missing}
        labels |= {f"It belongs under “{name}”": ("under", key) for key, name, _ in tree_repo.SEEDS}
        for n in nodes:
            row = t.frame(inner, "panel")
            row.pack(fill="x", pady=t.s(2))
            var = tk.StringVar(value="Leave it as it is")
            button = ttk.Menubutton(row, textvariable=var, style="Menubutton.TMenubutton")
            menu = t.menu(button)
            button.configure(menu=menu)
            for label in labels:
                menu.add_radiobutton(label=label, value=label, variable=var)
            button.pack(side="right")
            ttk.Label(row, text=n.name, style="Panel.TLabel").pack(side="left")
            self.choices.append((n.id, var))
        self.labels = labels
        buttons = t.frame(inner, "panel")
        buttons.pack(fill="x", pady=(t.s(8), 0))
        ttk.Button(buttons, text="Set up", style="Accent.TButton", command=self._apply).pack(side="left")
        ttk.Button(buttons, text="Not now", command=self._later).pack(side="left", padx=(t.s(8), 0))

    def _apply(self):
        chosen = {cid: self.labels[var.get()] for cid, var in self.choices if self.labels[var.get()]}
        try:
            left_out = self.ctl.apply_mapping(chosen)
        except ValueError as e:
            self.page.app.announce(str(e))
            return
        self.page.refresh()
        self.page.app.announce("Your contexts have their places. New sessions can find background automatically.")
        if left_out:
            messagebox.showinfo("Not added", f"{', '.join(left_out)}: you have a context with the same name that you left as it is, so no "
                                "second one was added. Choose “It is my …” for it if it is the same thing.", parent=self.page.frame)

    def _later(self):
        self.page.later = True
        self.page.refresh()
