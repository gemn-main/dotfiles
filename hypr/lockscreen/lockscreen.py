#!/usr/bin/env python3
"""
Локскрин для Hyprland (Wayland, gtk-layer-shell).

Поведение:
  * при запуске — размытые обои, время, дата, день недели; больше ничего;
  * любая клавиша / клик — появляется панель ввода пароля;
  * Esc — вернуться к часам; 10 секунд без ввода — тоже вернуться к часам;
  * верный пароль (по умолчанию 15263) — разблокировка.

Запуск:  python3 lockscreen.py
Флаги:   --state panel     сразу открыть панель пароля (для отладки)
         --timeout 3       таймаут возврата, секунды
         --self-test       run the logic self-test and exit
"""
import argparse
import fcntl
import cairo
import hashlib
import math
import os
import random
import signal
import sys
import time

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GtkLayerShell", "0.1")

from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, GtkLayerShell  # noqa: E402

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
BACKGROUND = os.path.join(BASE_DIR, "background.png")

# sha256("15263"); новый пароль: python3 -c 'import hashlib,sys; print(hashlib.sha256(sys.argv[1].encode()).hexdigest())' новый
PASSWORD_SHA256 = "34a6c02d8e9dd284333148fefe5c6b0473f81208d66d68c8204d9f5594a412d3"
DEFAULT_TIMEOUT = 30.0
LOCK_FILE = "/tmp/hypr-lockscreen-%d.lock" % os.getuid()

# клавиши-модификаторы не должны открывать поле пароля
MODIFIER_KEYS = {
    Gdk.KEY_Shift_L, Gdk.KEY_Shift_R,
    Gdk.KEY_Control_L, Gdk.KEY_Control_R,
    Gdk.KEY_Alt_L, Gdk.KEY_Alt_R,
    Gdk.KEY_Meta_L, Gdk.KEY_Meta_R,
    Gdk.KEY_Super_L, Gdk.KEY_Super_R,
    Gdk.KEY_Hyper_L, Gdk.KEY_Hyper_R,
    Gdk.KEY_Caps_Lock, Gdk.KEY_Num_Lock, Gdk.KEY_Scroll_Lock,
    Gdk.KEY_ISO_Level3_Shift, Gdk.KEY_ISO_Level5_Shift,
    Gdk.KEY_Mode_switch,
}

WEEKDAYS = [
    "Monday", "Tuesday", "Wednesday", "Thursday",
    "Friday", "Saturday", "Sunday",
]
MONTHS = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]

CSS = b"""
window { background-color: transparent; }

.time {
    font-family: "JetBrains Mono";
    font-size: 112px;
    font-weight: 200;
    color: rgba(240, 246, 251, 1.0);
}
.date {
    font-family: "JetBrains Mono";
    font-size: 25px;
    font-weight: 300;
    color: rgba(169, 219, 242, 0.88);
}

.card {
    background-color: rgba(13, 32, 49, 0.94);
    border-radius: 20px;
    border: 1px solid rgba(169, 219, 242, 0.28);
    box-shadow: 0 22px 70px rgba(0, 0, 0, 0.55);
}
.card.error {
    border-color: rgba(255, 110, 110, 0.90);
    background-color: rgba(46, 26, 34, 0.94);
}

.title { font-family: "JetBrains Mono"; font-size: 15px; color: rgba(180, 205, 222, 0.70); }

.pw {
    font-family: "JetBrains Mono";
    font-size: 24px;
    color: #F0F6FB;
    background: transparent;
    border: none;
    box-shadow: none;
}
.pw:focus { outline: none; }

.err  { font-family: "JetBrains Mono"; font-size: 13px; color: #FF8A7A; }
.hint { font-family: "JetBrains Mono"; font-size: 12px; color: rgba(190, 215, 232, 0.45); }
"""


def clock_strings(now=None):
    now = now or time.localtime()
    tm = time.strftime("%H:%M", now)
    date = "%s, %s %d" % (
        WEEKDAYS[now.tm_wday],
        MONTHS[now.tm_mon - 1],
        now.tm_mday,
    )
    return tm, date


class SnowLayer(Gtk.DrawingArea):
    """Медленный снегопад поверх фона локскрина (под часами и карточкой)."""

    def __init__(self, width, height):
        super().__init__()
        self.w, self.h = width, height
        self.set_size_request(width, height)
        self.set_halign(Gtk.Align.FILL)
        self.set_valign(Gtk.Align.FILL)
        self.set_can_focus(False)
        self._rng = random.Random(2027)
        self._t = 0.0
        scale = height / 2160.0
        self._flakes = []
        for _ in range(max(70, int(width * height / 56000))):
            self._flakes.append(
                {
                    "x": self._rng.uniform(0, width),
                    "y": self._rng.uniform(0, height),
                    "r": max(0.8, self._rng.uniform(1.1, 4.4) * scale),
                    "v": max(0.10, self._rng.uniform(0.30, 1.15) * scale),
                    "a": self._rng.uniform(0.22, 0.72),
                    "ph": self._rng.uniform(0, math.tau),
                    "sw": self._rng.uniform(0.25, 0.8) * scale,
                }
            )
        self._bokeh = []
        for _ in range(14):
            self._bokeh.append(
                {
                    "x": self._rng.uniform(0, width),
                    "y": self._rng.uniform(0, height),
                    "r": max(6.0, self._rng.uniform(7, 22) * scale),
                    "v": max(0.04, self._rng.uniform(0.08, 0.28) * scale),
                    "a": self._rng.uniform(0.07, 0.22),
                    "ph": self._rng.uniform(0, math.tau),
                    "sw": self._rng.uniform(0.2, 0.6) * scale,
                }
            )
        self.connect("draw", self._on_draw)
        GLib.timeout_add(40, self._tick)

    def _tick(self):
        self._t += 0.04
        for group in (self._flakes, self._bokeh):
            for f in group:
                f["y"] += f["v"] * 2.0
                f["x"] += math.sin(self._t * 0.55 + f["ph"]) * f["sw"] * 0.35
                if f["y"] > self.h + f["r"] * 2:
                    f["y"] = -f["r"] * 2
                    f["x"] = self._rng.uniform(0, self.w)
                if f["x"] > self.w + f["r"] * 2:
                    f["x"] = -f["r"] * 2
                elif f["x"] < -f["r"] * 2:
                    f["x"] = self.w + f["r"] * 2
        self.queue_draw()
        return True

    def _on_draw(self, _widget, cr):
        for f in self._bokeh:
            grad = cairo.RadialGradient(f["x"], f["y"], 0, f["x"], f["y"], f["r"])
            grad.add_color_stop_rgba(0.0, 0.86, 0.94, 1.0, f["a"])
            grad.add_color_stop_rgba(1.0, 0.86, 0.94, 1.0, 0.0)
            cr.set_source(grad)
            cr.arc(f["x"], f["y"], f["r"], 0, math.tau)
            cr.fill()
        for f in self._flakes:
            cr.set_source_rgba(0.90, 0.96, 1.0, f["a"])
            cr.arc(f["x"], f["y"], f["r"], 0, math.tau)
            cr.fill()
        return False


class View:
    """Одно окно локскрина на монитор."""

    def __init__(self, app, monitor):
        self.app = app
        self.monitor = monitor
        geom = monitor.get_geometry()
        self.width, self.height = geom.width, geom.height

        self.win = Gtk.Window()
        self.win.set_decorated(False)
        self.win.set_resizable(False)
        self.win.set_skip_taskbar_hint(True)
        self.win.set_skip_pager_hint(True)
        self.win.set_type_hint(Gdk.WindowTypeHint.NOTIFICATION)

        GtkLayerShell.init_for_window(self.win)
        GtkLayerShell.set_namespace(self.win, "lockscreen")
        GtkLayerShell.set_layer(self.win, GtkLayerShell.Layer.OVERLAY)
        GtkLayerShell.set_monitor(self.win, monitor)
        for edge in (
            GtkLayerShell.Edge.LEFT,
            GtkLayerShell.Edge.RIGHT,
            GtkLayerShell.Edge.TOP,
            GtkLayerShell.Edge.BOTTOM,
        ):
            GtkLayerShell.set_anchor(self.win, edge, True)
        GtkLayerShell.set_exclusive_zone(self.win, -1)
        GtkLayerShell.set_keyboard_mode(self.win, GtkLayerShell.KeyboardMode.EXCLUSIVE)

        # --------------------------------------------------------- фон
        pixbuf = app.load_background(self.width, self.height)
        self.bg = Gtk.Image.new_from_pixbuf(pixbuf)
        self.bg.set_halign(Gtk.Align.FILL)
        self.bg.set_valign(Gtk.Align.FILL)

        self.root = Gtk.Overlay()
        self.root.add(self.bg)
        self.snow = SnowLayer(self.width, self.height)
        self.root.add_overlay(self.snow)

        # --------------------------------------------------------- часы
        self.clock_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.clock_box.set_halign(Gtk.Align.START)
        self.clock_box.set_valign(Gtk.Align.START)
        self.clock_box.set_margin_start(max(40, int(self.width * 0.095)))
        self.clock_box.set_margin_top(max(40, int(self.height * 0.235)))

        self.time_label = Gtk.Label(label="")
        self.time_label.get_style_context().add_class("time")
        self.time_label.set_xalign(0.0)
        self.date_label = Gtk.Label(label="")
        self.date_label.get_style_context().add_class("date")
        self.date_label.set_xalign(0.0)
        self.date_label.set_margin_top(2)

        self.clock_box.pack_start(self.time_label, False, False, 0)
        self.clock_box.pack_start(self.date_label, False, False, 0)
        self.root.add_overlay(self.clock_box)

        # --------------------------------------------------------- панель пароля
        self.card = Gtk.EventBox()
        self.card.get_style_context().add_class("card")
        self.card.set_halign(Gtk.Align.CENTER)
        self.card.set_valign(Gtk.Align.CENTER)

        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        inner.set_size_request(380, -1)
        inner.set_margin_start(30)
        inner.set_margin_end(30)
        inner.set_margin_top(24)
        inner.set_margin_bottom(20)

        self.title = Gtk.Label(label="Enter password")
        self.title.get_style_context().add_class("title")

        self.entry = Gtk.Entry()
        self.entry.get_style_context().add_class("pw")
        self.entry.set_visibility(False)
        self.entry.set_invisible_char("•")
        self.entry.set_alignment(0.5)
        self.entry.set_has_frame(False)
        self.entry.set_size_request(340, 46)
        self.entry.set_halign(Gtk.Align.CENTER)

        self.error = Gtk.Label(label="")
        self.error.get_style_context().add_class("err")
        self.error.set_size_request(-1, 18)

        self.hint = Gtk.Label(label="Esc — back")
        self.hint.get_style_context().add_class("hint")

        inner.pack_start(self.title, False, False, 0)
        inner.pack_start(self.entry, False, False, 2)
        inner.pack_start(self.error, False, False, 0)
        inner.pack_start(self.hint, False, False, 4)
        self.card.add(inner)
        self.root.add_overlay(self.card)

        self.win.add(self.root)
        self.win.set_default_size(self.width, self.height)

        self.win.connect("key-press-event", self.app.on_window_key)
        self.win.connect("button-press-event", self.app.on_window_click)
        self.win.connect("realize", self._on_realize)
        self.entry.connect("key-press-event", self.app.on_entry_key)
        self.entry.connect("changed", self.app.on_entry_changed)
        self.entry.connect("activate", self.app.on_entry_activate)

        self.win.show_all()
        self._reset_panel_visual()
        self.entry.set_can_focus(False)
        GLib.idle_add(self._clear_focus)

    # ------------------------------------------------------------------ visuals
    def _on_realize(self, win):
        gdk_win = win.get_window()
        if gdk_win is None:
            return
        cursor = Gdk.Cursor.new_for_display(Gdk.Display.get_default(), Gdk.CursorType.BLANK_CURSOR)
        gdk_win.set_cursor(cursor)
        win.connect("size-allocate", self._on_size_allocate)

    def _on_size_allocate(self, win, alloc):
        gdk_win = win.get_window()
        if gdk_win is not None:
            gdk_win.set_opaque_region(cairo.Region(cairo.RectangleInt(0, 0, gdk_win.get_width(), gdk_win.get_height())))


    def _clear_focus(self):
        self.win.set_focus(None)
        return False

    def _reset_panel_visual(self):
        self.card.hide()
        self.entry.set_text("")
        self.error.set_text("")
        self.card.get_style_context().remove_class("error")

    def append_char(self, ch):
        self.set_password_text(self.entry.get_text() + ch)

    def set_password_text(self, text):
        self.entry.set_text(text)
        self.entry.set_position(len(text))
        self.entry.select_region(len(text), len(text))

    def show_panel(self):
        self.entry.set_can_focus(True)
        self.set_password_text("")
        self.error.set_text("")
        self.card.get_style_context().remove_class("error")
        self.card.show()
        GLib.idle_add(self._focus_entry)

    def _focus_entry(self):
        self.entry.grab_focus()
        return False

    def hide_panel(self):
        self.card.hide()
        self.entry.set_can_focus(False)
        self.set_password_text("")
        self.error.set_text("")
        self.card.get_style_context().remove_class("error")
        self.win.set_focus(None)

    def set_time(self):
        tm, date = clock_strings()
        if tm != self.time_label.get_text():
            self.time_label.set_text(tm)
        if date != self.date_label.get_text():
            self.date_label.set_text(date)



class LockApp:
    def __init__(self, opts):
        self.opts = opts
        self.timeout = opts.timeout
        self.state = "idle"
        self.deadline = None
        self.unlocking = False
        self.views = []
        self._pixbuf_cache = {}
        self._lock_fd = None

        if not opts.self_test:
            self._single_instance()

        self._setup_css()
        display = Gdk.Display.get_default()
        for i in range(display.get_n_monitors()):
            self.views.append(View(self, display.get_monitor(i)))

        for view in self.views:
            view.set_time()

        self._update_timer = GLib.timeout_add_seconds(1, self._on_second)
        self._tick_timer = GLib.timeout_add(500, self._tick)

        signal.signal(signal.SIGUSR1, lambda *_: GLib.idle_add(self.unlock))
        signal.signal(signal.SIGTERM, lambda *_: GLib.idle_add(self._quit))
        signal.signal(signal.SIGINT, lambda *_: GLib.idle_add(self._quit))

        if opts.state == "panel":
            GLib.timeout_add(80, self._start_in_panel)

    def _start_in_panel(self):
        self.reveal()
        demo_text = getattr(self.opts, "demo_text", None)
        if demo_text:
            for view in self.views:
                view.set_password_text(demo_text)
        if getattr(self.opts, "demo_error", False):
            GLib.timeout_add(120, self._demo_error)
        return False

    def _demo_error(self):
        self.submit("00000")
        return False

    # ------------------------------------------------------------------ infra
    def _single_instance(self):
        fd = os.open(LOCK_FILE, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            print("lockscreen: already running", file=sys.stderr)
            sys.exit(0)
        self._lock_fd = fd

    def _setup_css(self):
        settings = Gtk.Settings.get_default()
        if settings is not None:
            settings.set_property("gtk-entry-select-on-focus", False)
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    def load_background(self, w, h):
        key = (w, h)
        if key not in self._pixbuf_cache:
            try:
                pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(BACKGROUND, w, h, False)
            except GLib.Error as exc:
                print("lockscreen: failed to load %s: %s" % (BACKGROUND, exc), file=sys.stderr)
                pixbuf = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, w, h)
                pixbuf.fill(0x0B0E18FF)
            self._pixbuf_cache[key] = pixbuf
        return self._pixbuf_cache[key]

    def _on_second(self):
        for view in self.views:
            view.set_time()
        return True

    def _tick(self):
        if self.state == "panel" and self.deadline is not None and time.monotonic() >= self.deadline:
            self.hide_panel()
        return True

    # --------------------------------------------------------------- state
    def reveal(self):
        if self.unlocking or self.state == "panel":
            return
        self.state = "panel"
        self.deadline = time.monotonic() + self.timeout
        for view in self.views:
            view.show_panel()

    def hide_panel(self):
        if self.state != "panel":
            return
        self.state = "idle"
        self.deadline = None
        for view in self.views:
            view.hide_panel()

    def reset_timer(self):
        if self.state == "panel":
            self.deadline = time.monotonic() + self.timeout

    def clear_error(self):
        for view in self.views:
            view.error.set_text("")
            view.card.get_style_context().remove_class("error")

    def on_window_key(self, widget, event):
        if self.state != "panel":
            if event.keyval in MODIFIER_KEYS:
                return False
            self.reveal()
            ch = Gdk.keyval_to_unicode(event.keyval)
            if ch:
                c = chr(ch)
                if c.isprintable() and c not in "\r\n\t":
                    for view in self.views:
                        view.append_char(c)
            return True
        # страховка: Esc должен закрывать панель, даже если фокус не на поле ввода
        if event.keyval == Gdk.KEY_Escape:
            self.hide_panel()
            return True
        return False

    def on_window_click(self, widget, event):
        if self.state != "panel":
            self.reveal()
            return True
        return False

    def on_entry_key(self, entry, event):
        if event.keyval == Gdk.KEY_Escape:
            self.hide_panel()
            return True
        if event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self.submit(entry.get_text())
            return True
        if event.keyval in MODIFIER_KEYS:
            return False
        self.reset_timer()
        self.clear_error()
        return False

    def on_entry_changed(self, entry):
        self.reset_timer()

    def on_entry_activate(self, entry):
        self.submit(entry.get_text())

    def submit(self, text):
        if self.unlocking:
            return
        if text and hashlib.sha256(text.encode("utf-8")).hexdigest() == PASSWORD_SHA256:
            self.unlock()
            return
        for view in self.views:
            view.error.set_text("Wrong password")
            view.card.get_style_context().add_class("error")
            view.entry.set_text("")
        self.reset_timer()

    def unlock(self):
        if self.unlocking:
            return
        self.unlocking = True
        GLib.idle_add(self._quit)

    def _quit(self):
        Gtk.main_quit()
        return False


# ------------------------------------------------------------------ self-test
class _FakeKey:
    def __init__(self, keyval):
        self.keyval = keyval


def self_test(timeout=10.0):
    """Проверка логики состояний без интерактивного ввода."""
    fails = []

    def check(name, cond):
        print(("PASS " if cond else "FAIL ") + name)
        if not cond:
            fails.append(name)

    app = LockApp(argparse.Namespace(
        timeout=timeout, state="idle", self_test=True, verbose=False,
        demo_text=None, demo_error=False,
    ))
    view = app.views[0]

    def step1():
        app.on_window_key(view.win, _FakeKey(Gdk.KEY_Shift_L))
        check("modifier key does not open the panel", app.state == "idle")
        app.on_window_key(view.win, _FakeKey(Gdk.KEY_x))
        check("any key opens the panel", app.state == "panel")
        app.on_entry_key(view.entry, _FakeKey(Gdk.KEY_Escape))
        check("Esc returns to the clock", app.state == "idle")
        GLib.timeout_add(150, step2)
        return False

    def step2():
        app.reveal()
        check("panel reopens", app.state == "panel")
        app.submit("00000")
        check("wrong password is rejected", app.state == "panel" and not app.unlocking)
        check("error is shown", view.error.get_text() != "")
        app.timeout = 0.35
        app.reset_timer()
        GLib.timeout_add(800, step3)
        return False

    def step3():
        check("timeout returns to the clock", app.state == "idle")
        app.timeout = 10.0
        app.reveal()
        app.submit("15263")
        check("correct password unlocks", app.unlocking)
        finish()
        return False

    def finish():
        print("RESULT:", "OK" if not fails else "FAILED: " + ", ".join(fails))
        Gtk.main_quit()
        return False

    GLib.timeout_add(250, step1)
    Gtk.main()
    return 0 if not fails else 1


def main():
    parser = argparse.ArgumentParser(description="lock screen for Hyprland")
    parser.add_argument("--state", choices=["idle", "panel"], default="idle")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--demo-text", default=None, help="prefill the password field (debug)")
    parser.add_argument("--demo-error", action="store_true", help="show the error state")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    if args.self_test:
        sys.exit(self_test(args.timeout))

    app = LockApp(args)  # noqa: F841
    Gtk.main()


if __name__ == "__main__":
    main()
