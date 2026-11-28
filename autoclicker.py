import ctypes
import json
import queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import keyboard
import pyautogui

# ---------------------------------------------------------------------------
# Windows DPI Awareness & Win32 Click-Through Constants
# ---------------------------------------------------------------------------
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_FRAMECHANGED = 0x0020

ACTION_TYPES = ("Click", "Hold", "Rapid Click", "Swipe", "Wait")
ACTION_SHORT_LABELS = {
    "Click": "CLICK",
    "Hold": "HOLD",
    "Rapid Click": "RAPID",
    "Swipe": "SLIDE",
    "Wait": "WAIT",
}


def normalize_action_type(value):
    """Map user-facing aliases like 'Slide' or 'No Click' to canonical timeline action types."""
    if value == "Slide":
        return "Swipe"
    if value in ("No Click", "No-Click", "Wait (No Click)", "Delay"):
        return "Wait"
    return value

# Neo-Brutalist Light Palette (high contrast, crisp black borders, no dark mode)
PALETTE = {
    "bg": "#F5F5F0",
    "surface": "#EAEAE2",
    "white": "#FFFFFF",
    "ink": "#111111",
    "border": "#000000",
    "muted": "#555550",
    "accent_yellow": "#FFD60A",
    "accent_blue": "#007AFF",
    "accent_red": "#FF3B30",
    "accent_green": "#28CD41",
    "status_text": "#00FF66",
}

FONT_FAMILY = "Consolas"

pyautogui.PAUSE = 0
pyautogui.FAILSAFE = True


def enable_dpi_awareness():
    """Ensure Tkinter and PyAutoGUI share physical 1:1 screen pixel coordinates."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def set_click_through(hwnd, enable=True):
    """Toggle WS_EX_TRANSPARENT on a layered Win32 window for click-through."""
    try:
        user32 = ctypes.windll.user32
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if enable:
            style |= WS_EX_LAYERED | WS_EX_TRANSPARENT
        else:
            style = (style | WS_EX_LAYERED) & ~WS_EX_TRANSPARENT
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
        user32.SetWindowPos(
            hwnd, 0, 0, 0, 0, 0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED,
        )
    except Exception:
        pass


def safe_mouse_up():
    """Release left mouse button without raising during emergency abort."""
    try:
        pyautogui.mouseUp(button="left")
    except Exception:
        pass


class TargetMarker(tk.Toplevel):
    """Topmost, borderless 44x44 draggable screen reticle for a timeline step."""

    SIZE = 44

    def __init__(
        self,
        master,
        index,
        role,
        label_text,
        color="#FF3B30",
        x=400,
        y=300,
        on_move=None,
        on_select=None,
        on_context=None,
    ):
        super().__init__(master)
        self.index = index
        self.role = role  # "start" or "end"
        self.color = color
        self.on_move = on_move
        self.on_select = on_select
        self.on_context = on_context
        self.size = self.SIZE
        self.half = self.size // 2
        self._drag_x = 0
        self._drag_y = 0

        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.transparent_bg = "#010101"
        self.configure(bg=self.transparent_bg)
        self.attributes("-transparentcolor", self.transparent_bg)

        self.canvas = tk.Canvas(
            self,
            width=self.size,
            height=self.size,
            bg=self.transparent_bg,
            highlightthickness=0,
            cursor="fleur",
        )
        self.canvas.pack()

        # High-contrast Neo-Brutalist reticle: crisp black outer ring + colored ring
        pad = 3
        self.canvas.create_oval(
            pad, pad, self.size - pad, self.size - pad,
            fill=PALETTE["white"],
            outline=PALETTE["border"],
            width=4,
        )
        self.canvas.create_oval(
            pad + 3, pad + 3, self.size - pad - 3, self.size - pad - 3,
            fill="",
            outline=self.color,
            width=3,
        )
        # Perimeter crosshair ticks (center stays unobstructed for step label)
        mid = self.half
        self.canvas.create_line(mid, 1, mid, 9, fill=PALETTE["border"], width=2)
        self.canvas.create_line(mid, self.size - 9, mid, self.size - 1, fill=PALETTE["border"], width=2)
        self.canvas.create_line(1, mid, 9, mid, fill=PALETTE["border"], width=2)
        self.canvas.create_line(self.size - 9, mid, self.size - 1, mid, fill=PALETTE["border"], width=2)

        self.text_id = self.canvas.create_text(
            mid,
            mid,
            text=label_text,
            fill=PALETTE["border"],
            font=(FONT_FAMILY, 9, "bold"),
        )

        self.move_to(x, y)

        self.canvas.bind("<ButtonPress-1>", self._start_drag)
        self.canvas.bind("<B1-Motion>", self._do_drag)
        self.canvas.bind("<ButtonRelease-3>", self._open_context)
        self.canvas.bind("<Double-Button-1>", self._open_context)

    def _start_drag(self, event):
        self._drag_x = event.x
        self._drag_y = event.y
        if self.on_select:
            self.on_select(self.index)

    def _open_context(self, event):
        if self.on_context:
            self.on_context(self.index, self.role, event.x_root, event.y_root)

    def _do_drag(self, event):
        new_x = self.winfo_x() + (event.x - self._drag_x)
        new_y = self.winfo_y() + (event.y - self._drag_y)
        self.geometry(f"{self.size}x{self.size}+{new_x}+{new_y}")
        if self.on_move:
            self.on_move(self.index, self.role, new_x + self.half, new_y + self.half)

    def move_to(self, center_x, center_y):
        self.geometry(
            f"{self.size}x{self.size}+{int(center_x) - self.half}+{int(center_y) - self.half}"
        )

    def get_center(self):
        return (self.winfo_x() + self.half, self.winfo_y() + self.half)

    def update_label(self, text):
        self.canvas.itemconfigure(self.text_id, text=text)

    def set_passthrough(self, enabled):
        self.update_idletasks()
        try:
            hwnd = ctypes.windll.user32.GetParent(self.winfo_id())
            if hwnd == 0:
                hwnd = self.winfo_id()
            set_click_through(hwnd, enabled)
        except Exception:
            pass


class TimelineAutoClicker:
    """Main Neo-Brutalist control panel and execution engine."""

    def __init__(self, root):
        self.root = root
        self.root.title("TIMELINE OVERLAY AUTO CLICKER")
        self.root.attributes("-topmost", True)
        self.root.geometry("710x540+50+50")
        self.root.minsize(680, 500)
        self.root.configure(bg=PALETTE["bg"])

        self.actions = []
        self.markers = []
        self.running = False
        self._stop_event = threading.Event()
        self._ui_queue = queue.Queue()
        self._closing = False
        self.worker_thread = None
        self._mutable_widgets = []
        self._last_duration_value = "1.0"
        self._target_popup = None
        self._step_editor = None
        self._picker_state = None

        self._configure_styles()
        self._build_ui()
        self._on_action_type_changed()
        self._bind_hotkeys()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(25, self._poll_ui_queue)

    # ------------------------------------------------------------------
    # Styling & UI Construction
    # ------------------------------------------------------------------
    def _configure_styles(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")

        style.configure(
            "Brutal.Treeview",
            background=PALETTE["white"],
            fieldbackground=PALETTE["white"],
            foreground=PALETTE["border"],
            font=(FONT_FAMILY, 9),
            rowheight=25,
            borderwidth=0,
        )
        style.map(
            "Brutal.Treeview",
            background=[("selected", PALETTE["accent_yellow"])],
            foreground=[("selected", PALETTE["border"])],
        )
        style.configure(
            "Brutal.Treeview.Heading",
            background=PALETTE["surface"],
            foreground=PALETTE["border"],
            font=(FONT_FAMILY, 9, "bold"),
            relief="flat",
            borderwidth=1,
            padding=(4, 5),
        )
        style.map(
            "Brutal.Treeview.Heading",
            background=[("active", PALETTE["accent_yellow"])],
        )
        style.configure(
            "Brutal.TCombobox",
            fieldbackground=PALETTE["white"],
            background=PALETTE["surface"],
            foreground=PALETTE["border"],
            arrowcolor=PALETTE["border"],
            bordercolor=PALETTE["border"],
            lightcolor=PALETTE["border"],
            darkcolor=PALETTE["border"],
            padding=3,
        )
        style.map(
            "Brutal.TCombobox",
            fieldbackground=[("readonly", PALETTE["white"])],
            selectbackground=[("readonly", PALETTE["accent_yellow"])],
            selectforeground=[("readonly", PALETTE["border"])],
        )

    def _make_button(self, parent, text, command, bg, fg=PALETTE["border"], padx=10, pady=4, font_size=9):
        btn = tk.Button(
            parent,
            text=text,
            command=command,
            bg=bg,
            fg=fg,
            activebackground=PALETTE["accent_yellow"],
            activeforeground=PALETTE["border"],
            font=(FONT_FAMILY, font_size, "bold"),
            relief="solid",
            bd=2,
            highlightthickness=0,
            padx=padx,
            pady=pady,
            cursor="hand2",
        )
        return btn

    def _make_entry(self, parent, textvariable, width=8):
        return tk.Entry(
            parent,
            textvariable=textvariable,
            width=width,
            font=(FONT_FAMILY, 9, "bold"),
            bg=PALETTE["white"],
            fg=PALETTE["border"],
            disabledbackground="#DCDCD2",
            disabledforeground="#777770",
            relief="solid",
            bd=2,
            insertbackground=PALETTE["border"],
        )

    def _build_ui(self):
        # Header Bar
        header = tk.Frame(
            self.root,
            bg=PALETTE["ink"],
            padx=12,
            pady=9,
            highlightbackground=PALETTE["border"],
            highlightthickness=2,
        )
        header.pack(fill="x", padx=10, pady=(10, 0))

        tk.Label(
            header,
            text="TIMELINE OVERLAY SEQUENCER",
            fg=PALETTE["white"],
            bg=PALETTE["ink"],
            font=(FONT_FAMILY, 11, "bold"),
        ).pack(side="left")

        tk.Label(
            header,
            text="[F8: START/STOP | ESC: ABORT]",
            fg=PALETTE["accent_yellow"],
            bg=PALETTE["ink"],
            font=(FONT_FAMILY, 9, "bold"),
        ).pack(side="right")

        # Step Builder Card
        form = tk.Frame(
            self.root,
            bg=PALETTE["surface"],
            padx=10,
            pady=10,
            highlightbackground=PALETTE["border"],
            highlightthickness=2,
        )
        form.pack(fill="x", padx=10, pady=8)

        tk.Label(form, text="ACTION:", bg=PALETTE["surface"], fg=PALETTE["border"], font=(FONT_FAMILY, 9, "bold")).grid(
            row=0, column=0, sticky="w"
        )
        self.action_var = tk.StringVar(value="Hold")
        self.action_cb = ttk.Combobox(
            form,
            textvariable=self.action_var,
            state="readonly",
            width=13,
            values=ACTION_TYPES,
            style="Brutal.TCombobox",
            font=(FONT_FAMILY, 9, "bold"),
        )
        self.action_cb.grid(row=0, column=1, padx=(5, 12), sticky="w")
        self.action_cb.bind("<<ComboboxSelected>>", self._on_action_type_changed)

        tk.Label(form, text="DURATION (s):", bg=PALETTE["surface"], fg=PALETTE["border"], font=(FONT_FAMILY, 9, "bold")).grid(
            row=0, column=2, sticky="w"
        )
        self.dur_var = tk.StringVar(value="1.0")
        self.dur_entry = self._make_entry(form, self.dur_var, width=8)
        self.dur_entry.grid(row=0, column=3, padx=(5, 12), sticky="w")

        tk.Label(form, text="REST AFTER (s):", bg=PALETTE["surface"], fg=PALETTE["border"], font=(FONT_FAMILY, 9, "bold")).grid(
            row=0, column=4, sticky="w"
        )
        self.rest_var = tk.StringVar(value="1.0")
        self.rest_entry = self._make_entry(form, self.rest_var, width=8)
        self.rest_entry.grid(row=0, column=5, padx=(5, 0), sticky="w")

        tk.Label(form, text="INTERVAL (ms):", bg=PALETTE["surface"], fg=PALETTE["border"], font=(FONT_FAMILY, 9, "bold")).grid(
            row=1, column=0, sticky="w", pady=(8, 0)
        )
        self.interval_var = tk.StringVar(value="50")
        self.interval_entry = self._make_entry(form, self.interval_var, width=15)
        self.interval_entry.grid(row=1, column=1, padx=(5, 12), pady=(8, 0), sticky="w")

        self.hint_label = tk.Label(
            form,
            text="Hold left mouse button for Duration (s).",
            bg=PALETTE["surface"],
            fg=PALETTE["muted"],
            font=(FONT_FAMILY, 8, "bold"),
        )
        self.hint_label.grid(row=1, column=2, columnspan=2, sticky="w", pady=(8, 0))

        add_actions = tk.Frame(form, bg=PALETTE["surface"])
        add_actions.grid(row=1, column=4, columnspan=2, sticky="e", pady=(8, 0))

        self.pick_btn = self._make_button(
            add_actions,
            text="◎ PICK TARGET",
            command=self.open_target_picker,
            bg=PALETTE["accent_yellow"],
            fg=PALETTE["border"],
            padx=9,
            pady=3,
        )
        self.pick_btn.pack(side="left", padx=(0, 6))

        self.add_btn = self._make_button(
            add_actions,
            text="+ ADD STEP",
            command=self.add_step,
            bg=PALETTE["accent_blue"],
            fg=PALETTE["white"],
            padx=10,
            pady=3,
        )
        self.add_btn.pack(side="left")

        # Timeline Table Frame (crisp black border)
        table_outer = tk.Frame(
            self.root,
            bg=PALETTE["white"],
            highlightbackground=PALETTE["border"],
            highlightthickness=2,
        )
        table_outer.pack(fill="both", expand=True, padx=10)

        cols = ("#", "Type", "Start (X,Y)", "End (X,Y)", "Duration", "Rest")
        self.tree = ttk.Treeview(
            table_outer,
            columns=cols,
            show="headings",
            selectmode="browse",
            style="Brutal.Treeview",
        )
        widths = [40, 105, 125, 125, 115, 85]
        for col, w in zip(cols, widths):
            self.tree.heading(col, text=col)
            self.tree.column(col, width=w, minwidth=35, anchor="center")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<Double-Button-1>", self._on_tree_double_click)

        scrollbar = ttk.Scrollbar(table_outer, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")

        # Timeline Manipulation & Preset Row
        seq_bar = tk.Frame(self.root, bg=PALETTE["bg"], pady=8)
        seq_bar.pack(fill="x", padx=10)

        self.up_btn = self._make_button(seq_bar, "▲ UP", self.move_up, PALETTE["white"])
        self.up_btn.pack(side="left", padx=(0, 5))

        self.down_btn = self._make_button(seq_bar, "▼ DOWN", self.move_down, PALETTE["white"])
        self.down_btn.pack(side="left", padx=(0, 5))

        self.edit_btn = self._make_button(seq_bar, "EDIT", self.edit_selected, PALETTE["accent_yellow"])
        self.edit_btn.pack(side="left", padx=(0, 5))

        self.del_btn = self._make_button(
            seq_bar, "DELETE", self.delete_selected, PALETTE["accent_red"], fg=PALETTE["white"]
        )
        self.del_btn.pack(side="left", padx=(0, 5))

        self.clear_btn = self._make_button(seq_bar, "CLEAR ALL", self.clear_all, PALETTE["surface"])
        self.clear_btn.pack(side="left")

        self.load_btn = self._make_button(seq_bar, "LOAD JSON", self.load_preset, PALETTE["white"])
        self.load_btn.pack(side="right")

        self.save_btn = self._make_button(
            seq_bar, "SAVE JSON", self.save_preset, PALETTE["accent_yellow"]
        )
        self.save_btn.pack(side="right", padx=(0, 5))

        # Execution Options & Start/Stop Row
        exec_bar = tk.Frame(
            self.root,
            bg=PALETTE["surface"],
            padx=10,
            pady=8,
            highlightbackground=PALETTE["border"],
            highlightthickness=2,
        )
        exec_bar.pack(fill="x", padx=10, pady=(0, 8))

        self.loop_var = tk.BooleanVar(value=True)
        self.loop_chk = tk.Checkbutton(
            exec_bar,
            text="INFINITE LOOP",
            variable=self.loop_var,
            command=self._on_loop_toggled,
            bg=PALETTE["surface"],
            fg=PALETTE["border"],
            activebackground=PALETTE["surface"],
            selectcolor=PALETTE["white"],
            font=(FONT_FAMILY, 9, "bold"),
            cursor="hand2",
        )
        self.loop_chk.pack(side="left")

        tk.Label(
            exec_bar,
            text="REPEATS:",
            bg=PALETTE["surface"],
            fg=PALETTE["border"],
            font=(FONT_FAMILY, 9, "bold"),
        ).pack(side="left", padx=(12, 4))

        self.repeat_var = tk.StringVar(value="1")
        self.repeat_entry = self._make_entry(exec_bar, self.repeat_var, width=5)
        self.repeat_entry.pack(side="left")
        self._on_loop_toggled()

        self.hide_markers_var = tk.BooleanVar(value=False)
        self.hide_chk = tk.Checkbutton(
            exec_bar,
            text="HIDE TARGETS ON RUN",
            variable=self.hide_markers_var,
            bg=PALETTE["surface"],
            fg=PALETTE["border"],
            activebackground=PALETTE["surface"],
            selectcolor=PALETTE["white"],
            font=(FONT_FAMILY, 9, "bold"),
            cursor="hand2",
        )
        self.hide_chk.pack(side="left", padx=(14, 0))

        self.run_btn = self._make_button(
            exec_bar,
            text="▶ START (F8)",
            command=self.toggle_run,
            bg=PALETTE["accent_green"],
            fg=PALETTE["border"],
            padx=14,
            pady=4,
            font_size=10,
        )
        self.run_btn.pack(side="right")

        # Live Status Bar
        self.status_var = tk.StringVar(
            value="READY — PICK TARGET or + ADD STEP | Double-click step or EDIT to modify targets."
        )
        status_bar = tk.Label(
            self.root,
            textvariable=self.status_var,
            bg=PALETTE["ink"],
            fg=PALETTE["status_text"],
            font=(FONT_FAMILY, 9, "bold"),
            anchor="w",
            padx=10,
            pady=6,
            highlightbackground=PALETTE["border"],
            highlightthickness=2,
        )
        status_bar.pack(fill="x", padx=10, pady=(0, 10))

        self._mutable_widgets = [
            self.action_cb,
            self.dur_entry,
            self.rest_entry,
            self.interval_entry,
            self.pick_btn,
            self.add_btn,
            self.up_btn,
            self.down_btn,
            self.edit_btn,
            self.del_btn,
            self.clear_btn,
            self.save_btn,
            self.load_btn,
            self.loop_chk,
            self.repeat_entry,
            self.hide_chk,
        ]

    # ------------------------------------------------------------------
    # Form State & Hotkeys
    # ------------------------------------------------------------------
    def _on_action_type_changed(self, _event=None):
        act_type = self.action_var.get()
        hints = {
            "Click": "Single instant left-click at target.",
            "Hold": "Hold left mouse button for Duration (s).",
            "Rapid Click": "Click every Interval (ms) for Duration (s).",
            "Swipe": "Drag from Start (red) to End (blue E).",
            "Wait": "Wait (no click) for Duration (s).",
        }
        self.hint_label.configure(text=hints.get(act_type, ""))

        if act_type == "Click":
            current = self.dur_var.get().strip()
            if current and current != "-":
                self._last_duration_value = current
            self.dur_var.set("-")
            self.dur_entry.configure(state="disabled")
        else:
            if self.dur_var.get().strip() == "-":
                self.dur_var.set(self._last_duration_value)
            self.dur_entry.configure(state="normal")

        if act_type == "Rapid Click":
            self.interval_entry.configure(state="normal")
        else:
            self.interval_entry.configure(state="disabled")

    def _on_loop_toggled(self):
        if self.loop_var.get():
            self.repeat_entry.configure(state="disabled")
        else:
            self.repeat_entry.configure(state="normal")

    def _set_controls_enabled(self, enabled):
        for widget in self._mutable_widgets:
            if widget is self.action_cb:
                widget.configure(state="readonly" if enabled else "disabled")
            else:
                widget.configure(state="normal" if enabled else "disabled")
        if enabled:
            self._on_action_type_changed()
            self._on_loop_toggled()

    def _bind_hotkeys(self):
        try:
            keyboard.add_hotkey("f8", self._hotkey_toggle)
            keyboard.add_hotkey("esc", self._hotkey_abort)
        except Exception as exc:
            self.status_var.set(f"WARNING — Global hotkeys unavailable ({exc}).")

    def _hotkey_toggle(self):
        self._ui_queue.put(("toggle", None))

    def _hotkey_abort(self):
        # Immediately signal worker & release held mouse button before Tkinter queue runs
        if not self.running and self._picker_state is not None:
            self._ui_queue.put(("cancel_picker", None))
            return
        self._stop_event.set()
        safe_mouse_up()
        self._ui_queue.put(
            ("stop", (True, "ABORTED (ESC) — Mouse buttons released, targets unlocked."))
        )

    def _poll_ui_queue(self):
        if self._closing:
            return
        try:
            while True:
                kind, payload = self._ui_queue.get_nowait()
                if kind == "status":
                    self.status_var.set(payload)
                elif kind == "toggle":
                    self.toggle_run()
                elif kind == "cancel_picker":
                    self._close_target_picker(cancelled=True)
                elif kind == "stop":
                    aborted, status_override = payload
                    self.stop_execution(aborted=aborted, status_override=status_override)
        except queue.Empty:
            pass
        if not self._closing:
            self.root.after(25, self._poll_ui_queue)

    def _close_step_editor(self):
        if self._step_editor is not None:
            try:
                self._step_editor.destroy()
            except Exception:
                pass
            self._step_editor = None

    def _on_close(self):
        self._closing = True
        self.running = False
        self._stop_event.set()
        safe_mouse_up()
        self._close_target_popup()
        self._close_step_editor()
        self._close_target_picker(cancelled=True, restore_ui=False)
        try:
            keyboard.unhook_all_hotkeys()
        except Exception:
            pass
        for ms, me in self.markers:
            if ms:
                try:
                    ms.destroy()
                except Exception:
                    pass
            if me:
                try:
                    me.destroy()
                except Exception:
                    pass
        self.root.destroy()

    # ------------------------------------------------------------------
    # Timeline & Marker Management
    # ------------------------------------------------------------------
    @staticmethod
    def _format_step_row(index, act):
        if act["type"] == "Wait":
            start_str = "-"
            end_str = "-"
        else:
            start_str = f"({act['x1']}, {act['y1']})"
            end_str = f"({act['x2']}, {act['y2']})" if act["type"] == "Swipe" else "-"
        if act["type"] == "Click":
            dur_str = "-"
        elif act["type"] == "Rapid Click":
            dur_str = f"{act['duration']:g}s @ {int(round(act['interval'] * 1000))}ms"
        else:
            dur_str = f"{act['duration']:g}s"
        return (index + 1, act["type"], start_str, end_str, dur_str, f"{act['rest']:g}s")

    def _default_coords(self, idx):
        offset = (idx % 8) * 35
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x1 = min(max(30, 600 + offset), max(30, sw - 30))
        y1 = min(max(30, 380 + offset), max(30, sh - 30))
        return x1, y1

    def _create_markers_for_step(self, idx, step):
        if step["type"] == "Wait":
            return (None, None)
        m_start = TargetMarker(
            self.root,
            idx,
            "start",
            f"{idx + 1}",
            color=PALETTE["accent_red"],
            x=step["x1"],
            y=step["y1"],
            on_move=self._on_marker_moved,
            on_select=self._select_step_from_marker,
            on_context=self._open_target_popup,
        )
        m_end = None
        if step["type"] == "Swipe":
            m_end = TargetMarker(
                self.root,
                idx,
                "end",
                f"{idx + 1}E",
                color=PALETTE["accent_blue"],
                x=step["x2"],
                y=step["y2"],
                on_move=self._on_marker_moved,
                on_select=self._select_step_from_marker,
                on_context=self._open_target_popup,
            )
        return (m_start, m_end)

    def _sync_step_markers(self, idx):
        """Ensure on-screen markers for step `idx` match its action type and coordinates."""
        act = self.actions[idx]
        act_type = act["type"]
        m_start, m_end = self.markers[idx]

        if act_type == "Wait":
            if m_start is not None:
                m_start.destroy()
            if m_end is not None:
                m_end.destroy()
            self.markers[idx] = (None, None)
            act["x1"] = None
            act["y1"] = None
            act["x2"] = None
            act["y2"] = None
            return

        if act["x1"] is None or act["y1"] is None:
            act["x1"], act["y1"] = self._default_coords(idx)

        if m_start is None:
            m_start = TargetMarker(
                self.root,
                idx,
                "start",
                f"{idx + 1}",
                color=PALETTE["accent_red"],
                x=act["x1"],
                y=act["y1"],
                on_move=self._on_marker_moved,
                on_select=self._select_step_from_marker,
                on_context=self._open_target_popup,
            )
        else:
            m_start.index = idx
            m_start.update_label(f"{idx + 1}")
            m_start.move_to(act["x1"], act["y1"])

        if act_type == "Swipe":
            if act["x2"] is None or act["y2"] is None:
                screen_w = self.root.winfo_screenwidth()
                act["x2"] = min(screen_w - 30, act["x1"] + 150)
                act["y2"] = act["y1"]
            if m_end is None:
                m_end = TargetMarker(
                    self.root,
                    idx,
                    "end",
                    f"{idx + 1}E",
                    color=PALETTE["accent_blue"],
                    x=act["x2"],
                    y=act["y2"],
                    on_move=self._on_marker_moved,
                    on_select=self._select_step_from_marker,
                    on_context=self._open_target_popup,
                )
            else:
                m_end.index = idx
                m_end.update_label(f"{idx + 1}E")
                m_end.move_to(act["x2"], act["y2"])
        else:
            if m_end is not None:
                m_end.destroy()
                m_end = None
            act["x2"] = None
            act["y2"] = None

        self.markers[idx] = (m_start, m_end)

    def _select_step_from_marker(self, idx):
        iid = str(idx)
        if self.tree.exists(iid):
            self.tree.selection_set(iid)
            self.tree.focus(iid)
            self.tree.see(iid)
        if 0 <= idx < len(self.actions):
            act = self.actions[idx]
            label = ACTION_SHORT_LABELS.get(act["type"], act["type"])
            self.status_var.set(
                f"TARGET {idx + 1} [{label}] @ ({act['x1']}, {act['y1']}) — Drag to move | Right-click for options."
            )

    def _reindex_markers(self):
        for new_i, (ms, me) in enumerate(self.markers):
            if ms:
                ms.index = new_i
                ms.update_label(f"{new_i + 1}")
            if me:
                me.index = new_i
                me.update_label(f"{new_i + 1}E")

    def _refresh_table(self, select_idx=None):
        for item in self.tree.get_children():
            self.tree.delete(item)
        for i, act in enumerate(self.actions):
            self.tree.insert("", "end", iid=str(i), values=self._format_step_row(i, act))
        if select_idx is not None and 0 <= select_idx < len(self.actions):
            iid = str(select_idx)
            self.tree.selection_set(iid)
            self.tree.focus(iid)
            self.tree.see(iid)

    def _on_marker_moved(self, idx, role, cx, cy):
        if idx >= len(self.actions):
            return
        if role == "start":
            self.actions[idx]["x1"] = int(cx)
            self.actions[idx]["y1"] = int(cy)
        elif role == "end":
            self.actions[idx]["x2"] = int(cx)
            self.actions[idx]["y2"] = int(cy)

        iid = str(idx)
        if self.tree.exists(iid):
            self.tree.item(iid, values=self._format_step_row(idx, self.actions[idx]))

    def _add_step_record(self, act_type, start_x, start_y, end_x, end_y, duration, rest, interval_ms):
        act_type = normalize_action_type(act_type)
        idx = len(self.actions)
        is_wait = act_type == "Wait"
        step = {
            "type": act_type,
            "x1": None if is_wait else int(start_x),
            "y1": None if is_wait else int(start_y),
            "x2": int(end_x) if act_type == "Swipe" else None,
            "y2": int(end_y) if act_type == "Swipe" else None,
            "duration": 0.0 if act_type == "Click" else float(duration),
            "rest": float(rest),
            "interval": max(10, int(interval_ms)) / 1000.0,
        }
        self.actions.append(step)
        self.markers.append(self._create_markers_for_step(idx, step))
        self._refresh_table(select_idx=idx)
        if is_wait:
            self.status_var.set(
                f"STEP {idx + 1} [Wait] ADDED — No-click wait for {step['duration']:g}s."
            )
        else:
            self.status_var.set(
                f"STEP {idx + 1} [{act_type}] ADDED — Drag marker, right-click, or double-click row to edit."
            )
        return idx

    def add_step(self):
        if self.running:
            return
        act_type = self.action_var.get()
        try:
            duration = 0.0 if act_type == "Click" else float(self.dur_var.get())
            rest = float(self.rest_var.get())
            interval_ms = int(self.interval_var.get())
        except ValueError:
            messagebox.showerror(
                "Invalid Input",
                "Duration, Rest After, and Interval must be valid numbers.",
            )
            return

        if duration < 0 or rest < 0 or interval_ms < 10:
            messagebox.showerror(
                "Invalid Range",
                "Duration and Rest must be >= 0, and Interval must be >= 10 ms.",
            )
            return

        idx = len(self.actions)
        if act_type == "Wait":
            start_x, start_y, end_x, end_y = None, None, None, None
        else:
            start_x, start_y = self._default_coords(idx)
            end_x, end_y = (start_x + 150, start_y) if act_type == "Swipe" else (None, None)
        self._add_step_record(act_type, start_x, start_y, end_x, end_y, duration, rest, interval_ms)

    def set_step_type(self, idx, new_type):
        """Change an existing target step's action type and sync its screen markers."""
        if self.running or not (0 <= idx < len(self.actions)):
            return
        new_type = normalize_action_type(new_type)
        if new_type not in ACTION_TYPES:
            return

        act = self.actions[idx]
        old_type = act["type"]
        act["type"] = new_type

        if new_type == "Click":
            act["duration"] = 0.0
        elif old_type == "Click" and act["duration"] <= 0.0:
            act["duration"] = 1.0

        self._sync_step_markers(idx)

        iid = str(idx)
        if self.tree.exists(iid):
            self.tree.item(iid, values=self._format_step_row(idx, act))
            self.tree.selection_set(iid)
        self.status_var.set(f"TARGET {idx + 1} UPDATED -> [{new_type}].")

    # ------------------------------------------------------------------
    # Target Popover (Right-Click / Double-Click on Marker)
    # ------------------------------------------------------------------
    def _close_target_popup(self):
        if self._target_popup is not None:
            try:
                self._target_popup.destroy()
            except Exception:
                pass
            self._target_popup = None

    def _open_target_popup(self, idx, _role, rx, ry):
        if self.running or not (0 <= idx < len(self.actions)):
            return
        self._close_target_popup()
        self._select_step_from_marker(idx)

        pop = tk.Toplevel(self.root)
        pop.overrideredirect(True)
        pop.attributes("-topmost", True)
        pop.configure(
            bg=PALETTE["bg"],
            highlightbackground=PALETTE["border"],
            highlightthickness=2,
        )
        self._target_popup = pop

        act = self.actions[idx]

        # Header
        hdr = tk.Frame(pop, bg=PALETTE["ink"], padx=8, pady=5)
        hdr.pack(fill="x")
        tk.Label(
            hdr,
            text=f"TARGET #{idx + 1} ACTION",
            bg=PALETTE["ink"],
            fg=PALETTE["accent_yellow"],
            font=(FONT_FAMILY, 9, "bold"),
        ).pack(side="left")
        tk.Button(
            hdr,
            text="X",
            command=self._close_target_popup,
            bg=PALETTE["accent_red"],
            fg=PALETTE["white"],
            font=(FONT_FAMILY, 8, "bold"),
            relief="solid",
            bd=1,
            padx=5,
            cursor="hand2",
        ).pack(side="right")

        body = tk.Frame(pop, bg=PALETTE["surface"], padx=8, pady=8)
        body.pack(fill="both", expand=True)

        # Action Mode Buttons: Click | Hold | Slide (Swipe) | Rapid
        mode_row = tk.Frame(body, bg=PALETTE["surface"])
        mode_row.pack(fill="x", pady=(0, 8))

        dur_var = tk.StringVar(value=f"{act['duration']:g}" if act["type"] != "Click" else "1.0")
        int_var = tk.StringVar(value=str(int(round(act["interval"] * 1000))))
        rest_var = tk.StringVar(value=f"{act['rest']:g}")

        param_row = tk.Frame(body, bg=PALETTE["surface"])
        param_row.pack(fill="x", pady=(0, 8))

        tk.Label(param_row, text="DUR(s):", bg=PALETTE["surface"], fg=PALETTE["border"], font=(FONT_FAMILY, 8, "bold")).grid(row=0, column=0, sticky="w")
        dur_entry = self._make_entry(param_row, dur_var, width=6)
        dur_entry.grid(row=0, column=1, padx=(3, 8))

        tk.Label(param_row, text="INT(ms):", bg=PALETTE["surface"], fg=PALETTE["border"], font=(FONT_FAMILY, 8, "bold")).grid(row=0, column=2, sticky="w")
        int_entry = self._make_entry(param_row, int_var, width=6)
        int_entry.grid(row=0, column=3, padx=(3, 8))

        tk.Label(param_row, text="REST(s):", bg=PALETTE["surface"], fg=PALETTE["border"], font=(FONT_FAMILY, 8, "bold")).grid(row=0, column=4, sticky="w")
        rest_entry = self._make_entry(param_row, rest_var, width=6)
        rest_entry.grid(row=0, column=5, padx=(3, 0))

        mode_buttons = {}

        def sync_popup_fields():
            cur_type = self.actions[idx]["type"]
            for t, b in mode_buttons.items():
                b.configure(
                    bg=PALETTE["accent_yellow"] if t == cur_type else PALETTE["white"],
                    fg=PALETTE["border"],
                )
            dur_entry.configure(state="disabled" if cur_type == "Click" else "normal")
            int_entry.configure(state="normal" if cur_type == "Rapid Click" else "disabled")

        def choose_mode(target_type):
            self.set_step_type(idx, target_type)
            if target_type != "Click" and self.actions[idx]["duration"] > 0:
                dur_var.set(f"{self.actions[idx]['duration']:g}")
            sync_popup_fields()

        for act_type in ACTION_TYPES:
            btn = self._make_button(
                mode_row,
                text=ACTION_SHORT_LABELS[act_type],
                command=lambda t=act_type: choose_mode(t),
                bg=PALETTE["white"],
                padx=7,
                pady=2,
                font_size=8,
            )
            btn.pack(side="left", padx=(0, 4))
            mode_buttons[act_type] = btn

        sync_popup_fields()

        def apply_and_close(_event=None):
            if not (0 <= idx < len(self.actions)):
                self._close_target_popup()
                return
            cur_act = self.actions[idx]
            try:
                dur_val = 0.0 if cur_act["type"] == "Click" else float(dur_var.get())
                rest_val = float(rest_var.get())
                int_val = int(int_var.get())
                if dur_val < 0 or rest_val < 0 or int_val < 10:
                    raise ValueError
            except ValueError:
                messagebox.showerror("Invalid Input", "Check Duration (>=0), Rest (>=0), Interval (>=10ms).", parent=pop)
                return
            cur_act["duration"] = dur_val
            cur_act["rest"] = rest_val
            cur_act["interval"] = int_val / 1000.0
            iid = str(idx)
            if self.tree.exists(iid):
                self.tree.item(iid, values=self._format_step_row(idx, cur_act))
            self.status_var.set(f"TARGET {idx + 1} [{cur_act['type']}] UPDATED.")
            self._close_target_popup()

        def delete_from_popup():
            self._close_target_popup()
            iid = str(idx)
            if self.tree.exists(iid):
                self.tree.selection_set(iid)
                self.delete_selected()

        def open_full_editor():
            self._close_target_popup()
            self._open_step_editor(idx)

        btn_row = tk.Frame(body, bg=PALETTE["surface"])
        btn_row.pack(fill="x")
        self._make_button(
            btn_row, "DELETE", delete_from_popup, PALETTE["accent_red"], fg=PALETTE["white"], padx=8, pady=2, font_size=8
        ).pack(side="left")
        self._make_button(
            btn_row, "EDIT COORDS...", open_full_editor, PALETTE["accent_yellow"], padx=8, pady=2, font_size=8
        ).pack(side="left", padx=(6, 0))
        self._make_button(
            btn_row, "APPLY & CLOSE", apply_and_close, PALETTE["accent_green"], padx=10, pady=2, font_size=8
        ).pack(side="right")

        pop.bind("<Escape>", lambda _e: self._close_target_popup())
        pop.bind("<Return>", apply_and_close)

        pop.update_idletasks()
        pw, ph = pop.winfo_reqwidth(), pop.winfo_reqheight()
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        px = min(max(8, int(rx) + 24), sw - pw - 8)
        py = min(max(8, int(ry) - 10), sh - ph - 8)
        pop.geometry(f"+{px}+{py}")
        pop.focus_force()

    # ------------------------------------------------------------------
    # Interactive Screen Target Picker (Choose Target + Mode On Screen)
    # ------------------------------------------------------------------
    def _close_target_picker(self, cancelled=False, restore_ui=True):
        state = self._picker_state
        if state is None:
            return
        self._picker_state = None
        restore_win = state.get("restore_win")
        for win_key in ("bar", "capture"):
            win = state.get(win_key)
            if win is not None:
                try:
                    win.destroy()
                except Exception:
                    pass
        if restore_ui and not self._closing:
            self.root.deiconify()
            for ms, me in self.markers:
                if ms:
                    ms.deiconify()
                if me:
                    me.deiconify()
            if restore_win is not None:
                try:
                    if restore_win.winfo_exists():
                        restore_win.deiconify()
                        restore_win.lift()
                        restore_win.grab_set()
                        restore_win.focus_force()
                except Exception:
                    pass
            if cancelled:
                self.status_var.set("TARGET PICKER CANCELLED.")

    def open_target_picker(self, fixed_mode=None, step_num=None, on_picked=None, restore_win=None):
        """Open a translucent screen picker to place a new step or re-pick an existing target."""
        if self.running or self._picker_state is not None:
            return
        self._close_target_popup()

        if restore_win is not None:
            try:
                restore_win.grab_release()
                restore_win.withdraw()
            except Exception:
                pass

        # Withdraw panel & existing markers so the underlying target app is unobstructed
        self.root.withdraw()
        for ms, me in self.markers:
            if ms:
                ms.withdraw()
            if me:
                me.withdraw()
        self.root.update_idletasks()

        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()

        capture = tk.Toplevel(self.root)
        capture.overrideredirect(True)
        capture.attributes("-topmost", True)
        capture.attributes("-alpha", 0.22)
        capture.geometry(f"{sw}x{sh}+0+0")
        capture.configure(bg="#FFFFFF")

        canvas = tk.Canvas(capture, width=sw, height=sh, bg="#FFFFFF", highlightthickness=0, cursor="crosshair")
        canvas.pack(fill="both", expand=True)

        bar = tk.Toplevel(self.root)
        bar.overrideredirect(True)
        bar.attributes("-topmost", True)
        bar.configure(bg=PALETTE["surface"], highlightbackground=PALETTE["border"], highlightthickness=2)

        pick_only = on_picked is not None
        initial_mode = fixed_mode if fixed_mode in ACTION_TYPES else self.action_var.get()
        state = {
            "capture": capture,
            "bar": bar,
            "canvas": canvas,
            "mode": initial_mode,
            "slide_start": None,
            "preview_items": [],
            "restore_win": restore_win,
        }
        self._picker_state = state

        # Top mode bar layout
        top_row = tk.Frame(bar, bg=PALETTE["ink"], padx=10, pady=5)
        top_row.pack(fill="x")
        prompt_var = tk.StringVar()
        tk.Label(
            top_row,
            textvariable=prompt_var,
            bg=PALETTE["ink"],
            fg=PALETTE["accent_yellow"],
            font=(FONT_FAMILY, 9, "bold"),
        ).pack(side="left")

        controls_row = tk.Frame(bar, bg=PALETTE["surface"], padx=10, pady=7)
        controls_row.pack(fill="x")

        init_dur = self._last_duration_value if self.dur_var.get().strip() == "-" else self.dur_var.get()
        dur_var = tk.StringVar(value=init_dur)
        int_var = tk.StringVar(value=self.interval_var.get())
        rest_var = tk.StringVar(value=self.rest_var.get())

        mode_btns = {}
        dur_entry = None
        int_entry = None

        def clear_preview():
            for item_id in state["preview_items"]:
                canvas.delete(item_id)
            state["preview_items"].clear()

        def update_prompt():
            m = state["mode"]
            prefix = f"RE-PICK #{step_num} " if pick_only and step_num is not None else ""
            if m == "Swipe":
                if state["slide_start"] is None:
                    prompt_var.set(f"{prefix}SLIDE (SWIPE): Click START point on screen (Right-click or ESC to cancel)")
                else:
                    sx, sy = state["slide_start"]
                    prompt_var.set(f"{prefix}SLIDE (SWIPE): Start ({sx}, {sy}) set — Click END point on screen")
            elif m == "Wait":
                prompt_var.set("WAIT (NO CLICK): Click anywhere on screen to add Wait step (Right-click or ESC to cancel)")
            else:
                prompt_var.set(f"{prefix}{ACTION_SHORT_LABELS[m]}: Click target spot on screen (Right-click or ESC to cancel)")

        def select_mode(new_mode):
            state["mode"] = new_mode
            state["slide_start"] = None
            clear_preview()
            for t, b in mode_btns.items():
                b.configure(bg=PALETTE["accent_yellow"] if t == new_mode else PALETTE["white"])
            if dur_entry is not None:
                dur_entry.configure(state="disabled" if new_mode == "Click" else "normal")
            if int_entry is not None:
                int_entry.configure(state="normal" if new_mode == "Rapid Click" else "disabled")
            update_prompt()

        if pick_only:
            tk.Label(
                controls_row,
                text="Click new target coordinate on screen.",
                bg=PALETTE["surface"],
                fg=PALETTE["border"],
                font=(FONT_FAMILY, 9, "bold"),
            ).pack(side="left", padx=(0, 8))
        else:
            tk.Label(
                controls_row,
                text="TARGET ACTION:",
                bg=PALETTE["surface"],
                fg=PALETTE["border"],
                font=(FONT_FAMILY, 9, "bold"),
            ).pack(side="left", padx=(0, 6))

            for act_type in ACTION_TYPES:
                b = self._make_button(
                    controls_row,
                    text=ACTION_SHORT_LABELS[act_type],
                    command=lambda t=act_type: select_mode(t),
                    bg=PALETTE["white"],
                    padx=8,
                    pady=2,
                    font_size=8,
                )
                b.pack(side="left", padx=(0, 4))
                mode_btns[act_type] = b

            tk.Label(controls_row, text="DUR(s):", bg=PALETTE["surface"], fg=PALETTE["border"], font=(FONT_FAMILY, 8, "bold")).pack(side="left", padx=(8, 2))
            dur_entry = self._make_entry(controls_row, dur_var, width=5)
            dur_entry.pack(side="left")

            tk.Label(controls_row, text="INT(ms):", bg=PALETTE["surface"], fg=PALETTE["border"], font=(FONT_FAMILY, 8, "bold")).pack(side="left", padx=(6, 2))
            int_entry = self._make_entry(controls_row, int_var, width=5)
            int_entry.pack(side="left")

            tk.Label(controls_row, text="REST(s):", bg=PALETTE["surface"], fg=PALETTE["border"], font=(FONT_FAMILY, 8, "bold")).pack(side="left", padx=(6, 2))
            rest_entry = self._make_entry(controls_row, rest_var, width=5)
            rest_entry.pack(side="left")

        self._make_button(
            controls_row,
            text="CANCEL",
            command=lambda: self._close_target_picker(cancelled=True),
            bg=PALETTE["accent_red"],
            fg=PALETTE["white"],
            padx=8,
            pady=2,
            font_size=8,
        ).pack(side="left", padx=(10, 0))

        select_mode(state["mode"])

        bar.update_idletasks()
        bw = bar.winfo_reqwidth()
        bar.geometry(f"+{max(10, (sw - bw) // 2)}+16")

        def on_motion(event):
            if state["mode"] != "Swipe" or state["slide_start"] is None:
                return
            clear_preview()
            sx, sy = state["slide_start"]
            ex, ey = event.x_root, event.y_root
            state["preview_items"].append(
                canvas.create_oval(sx - 12, sy - 12, sx + 12, sy + 12, outline=PALETTE["accent_red"], width=4)
            )
            state["preview_items"].append(
                canvas.create_line(sx, sy, ex, ey, fill=PALETTE["border"], width=4, dash=(6, 4))
            )
            state["preview_items"].append(
                canvas.create_oval(ex - 12, ey - 12, ex + 12, ey + 12, outline=PALETTE["accent_blue"], width=4)
            )

        def on_pick_click(event):
            mode = state["mode"]
            if not pick_only:
                try:
                    dur_val = 0.0 if mode == "Click" else float(dur_var.get())
                    rest_val = float(rest_var.get())
                    int_val = int(int_var.get())
                    if dur_val < 0 or rest_val < 0 or int_val < 10:
                        raise ValueError
                except ValueError:
                    messagebox.showerror(
                        "Invalid Input",
                        "Duration (>=0), Rest (>=0), and Interval (>=10ms) must be valid numbers.",
                        parent=bar,
                    )
                    return

            cx, cy = int(event.x_root), int(event.y_root)
            if mode == "Swipe":
                if state["slide_start"] is None:
                    state["slide_start"] = (cx, cy)
                    on_motion(event)
                    update_prompt()
                    return
                sx, sy = state["slide_start"]
                self._close_target_picker(cancelled=False)
                if pick_only:
                    on_picked(sx, sy, cx, cy)
                else:
                    self._add_step_record("Swipe", sx, sy, cx, cy, dur_val, rest_val, int_val)
            elif mode == "Wait":
                self._close_target_picker(cancelled=False)
                if pick_only:
                    on_picked(None, None, None, None)
                else:
                    self._add_step_record("Wait", None, None, None, None, dur_val, rest_val, int_val)
            else:
                self._close_target_picker(cancelled=False)
                if pick_only:
                    on_picked(cx, cy, None, None)
                else:
                    self._add_step_record(mode, cx, cy, None, None, dur_val, rest_val, int_val)

        canvas.bind("<Button-1>", on_pick_click)
        canvas.bind("<Motion>", on_motion)
        canvas.bind("<Button-3>", lambda _e: self._close_target_picker(cancelled=True))
        capture.bind("<Escape>", lambda _e: self._close_target_picker(cancelled=True))
        bar.bind("<Escape>", lambda _e: self._close_target_picker(cancelled=True))
        capture.focus_force()

    def _selected_index(self):
        sel = self.tree.selection()
        if not sel:
            return None
        return int(sel[0])

    def _on_tree_double_click(self, event):
        if self.running:
            return
        row_id = self.tree.identify_row(event.y)
        if not row_id:
            return
        self.tree.selection_set(row_id)
        self._open_step_editor(int(row_id))

    def edit_selected(self):
        if self.running:
            return
        idx = self._selected_index()
        if idx is None:
            messagebox.showinfo("No Step Selected", "Select a step in the timeline first to edit it.")
            return
        self._open_step_editor(idx)

    def _open_step_editor(self, idx):
        """Open a modal editor to modify any previous step's action, targets, and timings."""
        if self.running or not (0 <= idx < len(self.actions)):
            return
        self._close_target_popup()
        self._close_step_editor()

        iid = str(idx)
        if self.tree.exists(iid):
            self.tree.selection_set(iid)
            self.tree.focus(iid)

        act = self.actions[idx]
        def_x, def_y = self._default_coords(idx)
        init_x1 = act["x1"] if act["x1"] is not None else def_x
        init_y1 = act["y1"] if act["y1"] is not None else def_y
        init_x2 = act["x2"] if act["x2"] is not None else min(self.root.winfo_screenwidth() - 30, init_x1 + 150)
        init_y2 = act["y2"] if act["y2"] is not None else init_y1
        init_dur = f"{act['duration']:g}" if act["type"] != "Click" else "1.0"

        editor = tk.Toplevel(self.root)
        editor.title(f"EDIT STEP #{idx + 1}")
        editor.attributes("-topmost", True)
        editor.transient(self.root)
        editor.resizable(False, False)
        editor.configure(bg=PALETTE["bg"], highlightbackground=PALETTE["border"], highlightthickness=2)
        self._step_editor = editor

        hdr = tk.Frame(editor, bg=PALETTE["ink"], padx=10, pady=6)
        hdr.pack(fill="x")
        tk.Label(
            hdr,
            text=f"EDIT TARGET / STEP #{idx + 1}",
            bg=PALETTE["ink"],
            fg=PALETTE["accent_yellow"],
            font=(FONT_FAMILY, 10, "bold"),
        ).pack(side="left")

        body = tk.Frame(editor, bg=PALETTE["surface"], padx=12, pady=10)
        body.pack(fill="both", expand=True)

        type_var = tk.StringVar(value=act["type"])
        x1_var = tk.StringVar(value="-" if act["type"] == "Wait" else str(init_x1))
        y1_var = tk.StringVar(value="-" if act["type"] == "Wait" else str(init_y1))
        x2_var = tk.StringVar(value=str(init_x2) if act["type"] == "Swipe" else "-")
        y2_var = tk.StringVar(value=str(init_y2) if act["type"] == "Swipe" else "-")
        dur_var = tk.StringVar(value="-" if act["type"] == "Click" else init_dur)
        int_var = tk.StringVar(value=str(int(round(act["interval"] * 1000))))
        rest_var = tk.StringVar(value=f"{act['rest']:g}")

        backup = {
            "x1": str(init_x1),
            "y1": str(init_y1),
            "x2": str(init_x2),
            "y2": str(init_y2),
            "dur": init_dur,
        }

        lbl_opts = {"bg": PALETTE["surface"], "fg": PALETTE["border"], "font": (FONT_FAMILY, 9, "bold")}

        tk.Label(body, text="ACTION TYPE:", **lbl_opts).grid(row=0, column=0, sticky="w", pady=(0, 8))
        type_cb = ttk.Combobox(
            body,
            textvariable=type_var,
            state="readonly",
            width=14,
            values=ACTION_TYPES,
            style="Brutal.TCombobox",
            font=(FONT_FAMILY, 9, "bold"),
        )
        type_cb.grid(row=0, column=1, columnspan=3, sticky="w", padx=(6, 8), pady=(0, 8))

        def repick_on_screen():
            cur_type = type_var.get()
            if cur_type == "Wait":
                return

            def apply_picked(sx, sy, ex, ey):
                if sx is not None and sy is not None:
                    x1_var.set(str(sx))
                    y1_var.set(str(sy))
                    backup["x1"] = str(sx)
                    backup["y1"] = str(sy)
                if cur_type == "Swipe" and ex is not None and ey is not None:
                    x2_var.set(str(ex))
                    y2_var.set(str(ey))
                    backup["x2"] = str(ex)
                    backup["y2"] = str(ey)

            self.open_target_picker(
                fixed_mode=cur_type,
                step_num=idx + 1,
                on_picked=apply_picked,
                restore_win=editor,
            )

        repick_btn = self._make_button(
            body,
            text="◎ RE-PICK ON SCREEN",
            command=repick_on_screen,
            bg=PALETTE["accent_yellow"],
            padx=8,
            pady=2,
            font_size=8,
        )
        repick_btn.grid(row=0, column=4, sticky="e", pady=(0, 8))

        tk.Label(body, text="START X1:", **lbl_opts).grid(row=1, column=0, sticky="w", pady=(0, 8))
        x1_entry = self._make_entry(body, x1_var, width=8)
        x1_entry.grid(row=1, column=1, sticky="w", padx=(6, 12), pady=(0, 8))

        tk.Label(body, text="START Y1:", **lbl_opts).grid(row=1, column=2, sticky="w", pady=(0, 8))
        y1_entry = self._make_entry(body, y1_var, width=8)
        y1_entry.grid(row=1, column=3, sticky="w", padx=(6, 0), pady=(0, 8))

        tk.Label(body, text="END X2:", **lbl_opts).grid(row=2, column=0, sticky="w", pady=(0, 8))
        x2_entry = self._make_entry(body, x2_var, width=8)
        x2_entry.grid(row=2, column=1, sticky="w", padx=(6, 12), pady=(0, 8))

        tk.Label(body, text="END Y2:", **lbl_opts).grid(row=2, column=2, sticky="w", pady=(0, 8))
        y2_entry = self._make_entry(body, y2_var, width=8)
        y2_entry.grid(row=2, column=3, sticky="w", padx=(6, 0), pady=(0, 8))

        tk.Label(body, text="DURATION (s):", **lbl_opts).grid(row=3, column=0, sticky="w", pady=(0, 8))
        dur_entry = self._make_entry(body, dur_var, width=8)
        dur_entry.grid(row=3, column=1, sticky="w", padx=(6, 12), pady=(0, 8))

        tk.Label(body, text="INTERVAL (ms):", **lbl_opts).grid(row=3, column=2, sticky="w", pady=(0, 8))
        int_entry = self._make_entry(body, int_var, width=8)
        int_entry.grid(row=3, column=3, sticky="w", padx=(6, 0), pady=(0, 8))

        tk.Label(body, text="REST AFTER (s):", **lbl_opts).grid(row=4, column=0, sticky="w", pady=(0, 10))
        rest_entry = self._make_entry(body, rest_var, width=8)
        rest_entry.grid(row=4, column=1, sticky="w", padx=(6, 12), pady=(0, 10))

        def sync_fields(_event=None):
            cur_type = type_var.get()
            for key, var in (("x1", x1_var), ("y1", y1_var), ("x2", x2_var), ("y2", y2_var), ("dur", dur_var)):
                val = var.get().strip()
                if val and val != "-":
                    backup[key] = val

            if cur_type == "Wait":
                x1_var.set("-")
                y1_var.set("-")
                x2_var.set("-")
                y2_var.set("-")
                for w in (x1_entry, y1_entry, x2_entry, y2_entry, repick_btn):
                    w.configure(state="disabled")
            else:
                if x1_var.get().strip() == "-":
                    x1_var.set(backup["x1"])
                if y1_var.get().strip() == "-":
                    y1_var.set(backup["y1"])
                for w in (x1_entry, y1_entry, repick_btn):
                    w.configure(state="normal")
                if cur_type == "Swipe":
                    if x2_var.get().strip() == "-":
                        x2_var.set(backup["x2"])
                    if y2_var.get().strip() == "-":
                        y2_var.set(backup["y2"])
                    x2_entry.configure(state="normal")
                    y2_entry.configure(state="normal")
                else:
                    x2_var.set("-")
                    y2_var.set("-")
                    x2_entry.configure(state="disabled")
                    y2_entry.configure(state="disabled")

            if cur_type == "Click":
                dur_var.set("-")
                dur_entry.configure(state="disabled")
            else:
                if dur_var.get().strip() == "-":
                    dur_var.set(backup["dur"])
                dur_entry.configure(state="normal")

            int_entry.configure(state="normal" if cur_type == "Rapid Click" else "disabled")

        type_cb.bind("<<ComboboxSelected>>", sync_fields)
        sync_fields()

        def save_changes(_event=None):
            new_type = normalize_action_type(type_var.get())
            try:
                if new_type == "Wait":
                    nx1 = ny1 = nx2 = ny2 = None
                else:
                    nx1 = int(x1_var.get())
                    ny1 = int(y1_var.get())
                    if new_type == "Swipe":
                        nx2 = int(x2_var.get())
                        ny2 = int(y2_var.get())
                    else:
                        nx2 = ny2 = None

                dur_val = 0.0 if new_type == "Click" else float(dur_var.get())
                rest_val = float(rest_var.get())
                int_val = int(int_var.get())
                if dur_val < 0 or rest_val < 0 or int_val < 10:
                    raise ValueError
            except ValueError:
                messagebox.showerror(
                    "Invalid Input",
                    "Enter valid integer coordinates, Duration >= 0, Rest >= 0, and Interval >= 10 ms.",
                    parent=editor,
                )
                return

            if not (0 <= idx < len(self.actions)):
                self._close_step_editor()
                return

            target = self.actions[idx]
            target["type"] = new_type
            target["x1"] = nx1
            target["y1"] = ny1
            target["x2"] = nx2
            target["y2"] = ny2
            target["duration"] = dur_val
            target["rest"] = rest_val
            target["interval"] = int_val / 1000.0

            self._sync_step_markers(idx)
            if self.tree.exists(iid):
                self.tree.item(iid, values=self._format_step_row(idx, target))
                self.tree.selection_set(iid)
            self.status_var.set(f"STEP {idx + 1} [{new_type}] UPDATED.")
            self._close_step_editor()

        btn_row = tk.Frame(body, bg=PALETTE["surface"])
        btn_row.grid(row=5, column=0, columnspan=5, sticky="ew")
        self._make_button(
            btn_row, "CANCEL", self._close_step_editor, PALETTE["white"], padx=10, pady=3, font_size=9
        ).pack(side="left")
        self._make_button(
            btn_row, "SAVE CHANGES", save_changes, PALETTE["accent_green"], padx=12, pady=3, font_size=9
        ).pack(side="right")

        editor.protocol("WM_DELETE_WINDOW", self._close_step_editor)
        editor.bind("<Escape>", lambda _e: self._close_step_editor())
        editor.bind("<Return>", save_changes)

        editor.update_idletasks()
        ew, eh = editor.winfo_reqwidth(), editor.winfo_reqheight()
        rx = self.root.winfo_rootx() + max(20, (self.root.winfo_width() - ew) // 2)
        ry = self.root.winfo_rooty() + max(20, (self.root.winfo_height() - eh) // 2)
        editor.geometry(f"+{rx}+{ry}")
        editor.grab_set()
        editor.focus_force()

    def delete_selected(self):
        if self.running:
            return
        self._close_target_popup()
        idx = self._selected_index()
        if idx is None:
            return
        m_start, m_end = self.markers.pop(idx)
        if m_start:
            m_start.destroy()
        if m_end:
            m_end.destroy()
        self.actions.pop(idx)

        self._reindex_markers()
        next_sel = min(idx, len(self.actions) - 1) if self.actions else None
        self._refresh_table(select_idx=next_sel)
        self.status_var.set(f"DELETED STEP {idx + 1}.")

    def move_up(self):
        if self.running:
            return
        self._close_target_popup()
        idx = self._selected_index()
        if idx is None or idx == 0:
            return
        self.actions[idx - 1], self.actions[idx] = self.actions[idx], self.actions[idx - 1]
        self.markers[idx - 1], self.markers[idx] = self.markers[idx], self.markers[idx - 1]
        self._reindex_markers()
        self._refresh_table(select_idx=idx - 1)

    def move_down(self):
        if self.running:
            return
        self._close_target_popup()
        idx = self._selected_index()
        if idx is None or idx >= len(self.actions) - 1:
            return
        self.actions[idx + 1], self.actions[idx] = self.actions[idx], self.actions[idx + 1]
        self.markers[idx + 1], self.markers[idx] = self.markers[idx], self.markers[idx + 1]
        self._reindex_markers()
        self._refresh_table(select_idx=idx + 1)

    def clear_all(self):
        if self.running:
            return
        self._close_target_popup()
        self._close_step_editor()
        for ms, me in self.markers:
            if ms:
                ms.destroy()
            if me:
                me.destroy()
        self.markers.clear()
        self.actions.clear()
        self._refresh_table()
        self.status_var.set("TIMELINE CLEARED.")

    # ------------------------------------------------------------------
    # JSON Presets
    # ------------------------------------------------------------------
    def save_preset(self):
        if self.running:
            return
        if not self.actions:
            messagebox.showwarning("Empty Timeline", "Add at least one step before saving.")
            return
        path = filedialog.asksaveasfilename(
            title="Save Timeline Preset",
            defaultextension=".json",
            filetypes=[("JSON Preset", "*.json"), ("All Files", "*.*")],
        )
        if not path:
            return

        try:
            repeat_val = max(1, int(self.repeat_var.get()))
        except ValueError:
            repeat_val = 1

        payload = {
            "version": 1,
            "infinite_loop": bool(self.loop_var.get()),
            "repeat_count": repeat_val,
            "hide_markers_on_run": bool(self.hide_markers_var.get()),
            "steps": [
                {
                    "type": act["type"],
                    "x1": int(act["x1"]) if act["x1"] is not None else None,
                    "y1": int(act["y1"]) if act["y1"] is not None else None,
                    "x2": int(act["x2"]) if act["x2"] is not None else None,
                    "y2": int(act["y2"]) if act["y2"] is not None else None,
                    "duration": float(act["duration"]),
                    "rest": float(act["rest"]),
                    "interval_ms": max(10, int(round(act["interval"] * 1000))),
                }
                for act in self.actions
            ],
        }
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
            self.status_var.set(f"PRESET SAVED — {len(self.actions)} step(s).")
        except OSError as exc:
            messagebox.showerror("Save Failed", f"Could not save preset:\n{exc}")

    def load_preset(self):
        if self.running:
            return
        path = filedialog.askopenfilename(
            title="Load Timeline Preset",
            filetypes=[("JSON Preset", "*.json"), ("All Files", "*.*")],
        )
        if not path:
            return

        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            raw_steps = data["steps"] if isinstance(data, dict) else data
            if not isinstance(raw_steps, list):
                raise ValueError("Preset 'steps' must be a list.")

            parsed_steps = []
            for item in raw_steps:
                act_type = normalize_action_type(item["type"])
                if act_type not in ACTION_TYPES:
                    raise ValueError(f"Unsupported action type: {act_type}")
                if act_type == "Wait":
                    x1 = y1 = x2 = y2 = None
                else:
                    x1, y1 = int(item["x1"]), int(item["y1"])
                    x2 = int(item["x2"]) if item.get("x2") is not None else None
                    y2 = int(item["y2"]) if item.get("y2") is not None else None
                    if act_type == "Swipe" and (x2 is None or y2 is None):
                        x2, y2 = x1 + 150, y1
                duration = max(0.0, float(item.get("duration", 0.0)))
                rest = max(0.0, float(item.get("rest", 0.0)))
                if "interval_ms" in item:
                    interval_s = max(10, int(item["interval_ms"])) / 1000.0
                else:
                    interval_s = max(0.01, float(item.get("interval", 0.05)))
                parsed_steps.append(
                    {
                        "type": act_type,
                        "x1": x1,
                        "y1": y1,
                        "x2": x2,
                        "y2": y2,
                        "duration": duration,
                        "rest": rest,
                        "interval": interval_s,
                    }
                )
        except Exception as exc:
            messagebox.showerror("Load Failed", f"Invalid preset file:\n{exc}")
            return

        self.clear_all()
        if isinstance(data, dict):
            if "infinite_loop" in data:
                self.loop_var.set(bool(data["infinite_loop"]))
            if "repeat_count" in data:
                self.repeat_var.set(str(max(1, int(data["repeat_count"]))))
            if "hide_markers_on_run" in data:
                self.hide_markers_var.set(bool(data["hide_markers_on_run"]))
            self._on_loop_toggled()

        for idx, step in enumerate(parsed_steps):
            self.actions.append(step)
            self.markers.append(self._create_markers_for_step(idx, step))

        self._refresh_table(select_idx=0 if self.actions else None)
        self.status_var.set(f"PRESET LOADED — {len(self.actions)} step(s) restored.")

    # ------------------------------------------------------------------
    # Execution Engine
    # ------------------------------------------------------------------
    def _set_markers_run_state(self, running):
        hide = self.hide_markers_var.get()
        for ms, me in self.markers:
            for marker in (ms, me):
                if marker is None:
                    continue
                if running and hide:
                    marker.withdraw()
                else:
                    marker.deiconify()
                    marker.set_passthrough(running)

    def toggle_run(self):
        if self.running:
            self.stop_execution(aborted=False)
        else:
            self.start_execution()

    def start_execution(self):
        if self.running:
            return
        self._close_target_popup()
        if not self.actions:
            messagebox.showwarning("Empty Timeline", "Add at least one action step first.")
            return

        infinite = bool(self.loop_var.get())
        repeat_count = 0
        if not infinite:
            try:
                repeat_count = int(self.repeat_var.get())
                if repeat_count < 1:
                    raise ValueError
            except ValueError:
                messagebox.showerror("Invalid Repeat Count", "Repeat Count must be an integer >= 1.")
                return

        # Snapshot actions so execution is isolated from UI state
        steps_snapshot = [dict(step) for step in self.actions]

        self.running = True
        self._stop_event.clear()
        self._set_controls_enabled(False)
        self.run_btn.configure(text="■ STOP (F8)", bg=PALETTE["accent_red"], fg=PALETTE["white"])
        self._set_markers_run_state(True)

        self.worker_thread = threading.Thread(
            target=self._run_loop,
            args=(steps_snapshot, infinite, repeat_count),
            daemon=True,
        )
        self.worker_thread.start()

    def stop_execution(self, aborted=False, status_override=None):
        was_running = self.running
        self.running = False
        self._stop_event.set()
        safe_mouse_up()
        self._set_markers_run_state(False)
        self._set_controls_enabled(True)
        self.run_btn.configure(text="▶ START (F8)", bg=PALETTE["accent_green"], fg=PALETTE["border"])
        if status_override:
            self.status_var.set(status_override)
        elif aborted and was_running:
            self.status_var.set("ABORTED (ESC) — Mouse buttons released, targets unlocked.")
        elif was_running:
            self.status_var.set("STOPPED — Targets unlocked for dragging.")

    def _set_status_async(self, text):
        self._ui_queue.put(("status", text))

    def _interruptible_sleep(self, seconds):
        end_time = time.perf_counter() + max(0.0, seconds)
        while not self._stop_event.is_set():
            remaining = end_time - time.perf_counter()
            if remaining <= 0:
                break
            self._stop_event.wait(timeout=min(0.02, remaining))

    def _interruptible_swipe(self, x1, y1, x2, y2, duration):
        total = max(0.05, duration)
        pyautogui.moveTo(x1, y1)
        pyautogui.mouseDown(x1, y1, button="left")
        try:
            start_t = time.perf_counter()
            while not self._stop_event.is_set():
                elapsed = time.perf_counter() - start_t
                progress = min(1.0, elapsed / total)
                nx = int(round(x1 + (x2 - x1) * progress))
                ny = int(round(y1 + (y2 - y1) * progress))
                pyautogui.moveTo(nx, ny)
                if progress >= 1.0:
                    break
                remaining = total - elapsed
                self._stop_event.wait(timeout=min(0.02, max(0.001, remaining)))
        finally:
            safe_mouse_up()

    def _run_loop(self, steps, infinite, repeat_count):
        loop_idx = 0
        completed_naturally = True

        try:
            while not self._stop_event.is_set():
                if not infinite and loop_idx >= repeat_count:
                    break
                loop_idx += 1
                loop_tag = f"Loop {loop_idx}/∞" if infinite else f"Loop {loop_idx}/{repeat_count}"

                for i, act in enumerate(steps):
                    if self._stop_event.is_set():
                        completed_naturally = False
                        break

                    act_type = act["type"]
                    x1, y1 = act["x1"], act["y1"]
                    self._set_status_async(
                        f"RUNNING [{loop_tag}] — Step {i + 1}/{len(steps)} [{act_type}]..."
                    )

                    if act_type == "Click":
                        pyautogui.click(x1, y1)

                    elif act_type == "Hold":
                        pyautogui.moveTo(x1, y1)
                        pyautogui.mouseDown(x1, y1, button="left")
                        try:
                            self._interruptible_sleep(act["duration"])
                        finally:
                            safe_mouse_up()

                    elif act_type == "Rapid Click":
                        end_t = time.perf_counter() + act["duration"]
                        while not self._stop_event.is_set() and time.perf_counter() < end_t:
                            pyautogui.click(x1, y1)
                            remaining = end_t - time.perf_counter()
                            if remaining <= 0:
                                break
                            self._interruptible_sleep(min(act["interval"], remaining))

                    elif act_type == "Swipe":
                        self._interruptible_swipe(x1, y1, act["x2"], act["y2"], act["duration"])

                    elif act_type == "Wait":
                        self._interruptible_sleep(act["duration"])

                    if not self._stop_event.is_set() and act["rest"] > 0:
                        self._set_status_async(
                            f"RESTING [{loop_tag}] — Step {i + 1}/{len(steps)} ({act['rest']:g}s)..."
                        )
                        self._interruptible_sleep(act["rest"])

                if self._stop_event.is_set():
                    completed_naturally = False
                    break
        except pyautogui.FailSafeException:
            safe_mouse_up()
            self._ui_queue.put(
                ("stop", (False, "FAIL-SAFE ABORT — Cursor moved to screen corner."))
            )
            return
        except Exception as exc:
            safe_mouse_up()
            self._ui_queue.put(
                ("stop", (False, f"ERROR — Execution halted: {exc}"))
            )
            return

        if completed_naturally and not self._stop_event.is_set():
            self._ui_queue.put(
                ("stop", (False, f"COMPLETED — Finished {loop_idx} cycle(s). Targets unlocked."))
            )


if __name__ == "__main__":
    enable_dpi_awareness()
    root = tk.Tk()
    app = TimelineAutoClicker(root)
    root.mainloop()
