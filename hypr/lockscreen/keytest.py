#!/usr/bin/env python3
"""Проверка реальной доставки клавиш в локскрин (синтетические Gdk-события)."""
import importlib.util
import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

spec = importlib.util.spec_from_file_location(
    "lockscreen", "/home/user/.config/hypr/lockscreen/lockscreen.py"
)
ls = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ls)

import argparse  # noqa: E402

app = ls.LockApp(
    argparse.Namespace(
        timeout=10.0,
        state="idle",
        self_test=True,
        verbose=False,
        demo_text=None,
        demo_error=False,
    )
)
view = app.views[0]
results = []


def check(name, cond):
    results.append(cond)
    print(("PASS " if cond else "FAIL ") + name)


def inject(window, keyval):
    ev = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
    ev.window = window
    ev.keyval = keyval
    ev.state = Gdk.ModifierType(0)
    ev.send_event = True
    Gtk.main_do_event(ev)


def s1():
    check("start: clock", app.state == "idle")
    inject(view.win.get_window(), Gdk.KEY_x)
    check("key opens the panel", app.state == "panel")
    check("first typed key lands in the field", view.entry.get_text() == "x")
    GLib.timeout_add(400, s2)
    return False


def s2():
    inject(view.entry.get_window(), Gdk.KEY_Escape)
    check("Esc hides the panel", app.state == "idle")
    GLib.timeout_add(250, s3)
    return False


def s3():
    app.reveal()
    GLib.timeout_add(350, s3b)
    return False

def s3b():
    view.entry.set_text("00000")
    inject(view.entry.get_window(), Gdk.KEY_Return)
    check("wrong password keeps the panel", app.state == "panel" and not app.unlocking)
    check("error is shown", view.error.get_text() != "")
    GLib.timeout_add(400, s4)
    return False


def s4():
    view.entry.set_text("15263")
    inject(view.entry.get_window(), Gdk.KEY_Return)
    check("correct password unlocks", app.unlocking)
    finish()
    return False


def finish():
    print("RESULT:", "OK" if all(results) else "FAILED")
    Gtk.main_quit()
    return False


GLib.timeout_add(500, s1)
GLib.timeout_add(4000, finish)
Gtk.main()
sys.exit(0 if all(results) else 1)
