#!/usr/bin/env python3
"""Render the README and marketplace images from the plugins' real UI.

scripts/preview/shell.qml puts the real widget and its service on a made-up
desktop (a stock theme's wallpaper under a stand-in for the Omarchy bar)
and grabs it, as someone with the whole family installed sees it: beside
them are the hyprmoncfg panel's bar widget and preview guard, loaded from a
checkout of crmne/omarchy-hyprmoncfg (by default ../omarchy-hyprmoncfg, or
--panel DIR), and a right-click on a number opens the panel's Workspaces
page through the panel's own service. They are fed a fictional desk: a
fake Hyprland IPC serves three displays and their workspaces (one urgent),
and the panel's own preview fixture (its tools/render-preview.py) serves
the workspace plan and the editor's state as a fake hyprmoncfg daemon,
both on sockets in a private runtime directory. Nothing reads this
computer's monitors, workspaces or windows, and nothing reaches the
running Hyprland or hyprmoncfgd. Each run uses a stock Omarchy theme,
generated with Omarchy's own templates into a throwaway HOME, so the
images never show the theme in use here; fonts still come from ~/.config.

Quickshell is scaled to draw at exactly 2x (the desktop, so the planner
fits beside the bar) or 3x (the bar alone) device pixels, and the windows
are grabbed directly, so nothing is resampled. It needs a running Wayland
session, since the desktop is a layer-shell surface: it is on screen for a
few seconds, and neither it nor the planner takes the keyboard.

    preview.png      the bar on a desktop, with the planner open. The
                     marketplace card shows only a band from the middle,
                     about 2.7 times as wide as it is tall, so the bar and
                     the planner's displays sit in that band, below a title.
    preview-bar.png  the grouped numbers alone in several themes, enlarged.

    scripts/render-preview.py [--only hero|bar]... [--panel DIR] [--keep DIR]
"""

import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

from PIL import Image, ImageDraw, ImageFilter, ImageFont


ROOT = Path(__file__).resolve().parent.parent
OMARCHY = Path(os.environ.get("OMARCHY_PATH", "/usr/share/omarchy"))
SHELL = OMARCHY / "shell"
THEMES = OMARCHY / "themes"

HERO_THEME, HERO_WALLPAPER = "miasma", "omarchy.webp"
HERO_SCALE, BAR_SCALE = 2, 3
PANEL = ROOT.parent / "omarchy-hyprmoncfg"
TITLE = "hyprmoncfg Workspaces"
TAGLINE = "Your workspaces in the bar, grouped by the screen they are on."
# (theme, widget settings, label)
BAR_ROWS = [
    ("miasma", {}, "Miasma"),
    ("matte-black", {"accentFocused": True}, "Matte Black, focused workspace accented"),
    ("everforest", {}, "Everforest"),
    ("catppuccin-latte", {}, "Catppuccin Latte"),
]


# ---- A fictional desk: a 32" monitor, the laptop under it and a 27" beside
# it, in Hyprland's own JSON. Workspaces 3, 6 and 9 are planned but empty;
# 5 has a window asking for attention.

def monitor(index, name, make, model, serial, mode, x, y, scale, active, focused=False):
    width, height, refresh = mode
    return {
        "id": index, "name": name, "description": f"{make} {model} {serial}", "make": make, "model": model,
        "serial": serial, "width": width, "height": height, "refreshRate": refresh, "x": x, "y": y,
        "activeWorkspace": {"id": active, "name": str(active)}, "specialWorkspace": {"id": 0, "name": ""},
        "reserved": [0, 0, 0, 0], "scale": scale, "transform": 0, "focused": focused, "dpmsStatus": True,
        "vrr": False, "disabled": False, "mirrorOf": "none",
    }


MONITORS = [
    monitor(0, "DP-3", "Aster", "Studio 32U", "AS32U-7731", (3840, 2160, 144.0), 0, 0, 1.5, 2, focused=True),
    monitor(1, "eDP-1", "Kite", "K4", "K4-20417", (2880, 1800, 120.0), 320, 1440, 1.5, 4),
    monitor(2, "HDMI-A-2", "Kestrel", "K27 QHD", "K27Q-0093", (2560, 1440, 100.0), 2560, 144, 1.25, 7),
]
# Workspace: (display, windows)
WINDOWS = {1: ("DP-3", 2), 2: ("DP-3", 1), 4: ("eDP-1", 1), 5: ("eDP-1", 1), 7: ("HDMI-A-2", 1), 8: ("HDMI-A-2", 2)}
URGENT = 5
PLAN = {"DP-3": [1, 2, 3], "eDP-1": [4, 5, 6], "HDMI-A-2": [7, 8, 9]}


def hyprland_state():
    index = {m["name"]: m["id"] for m in MONITORS}
    workspaces, clients = [], []
    for wid, (name, count) in sorted(WINDOWS.items()):
        addresses = [f"5a{wid:02d}{n:02d}" for n in range(count)]
        workspaces.append({
            "address": str(wid), "id": wid, "type": "normal", "name": str(wid), "monitor": name,
            "monitorID": index[name], "windows": count, "hasfullscreen": False, "lastwindow": "0x" + addresses[-1],
            "lastwindowtitle": "", "ispersistent": False, "tiledLayout": "dwindle",
        })
        for address in addresses:
            clients.append({
                "address": "0x" + address, "mapped": True, "hidden": False, "at": [0, 0], "size": [800, 600],
                "workspace": {"id": wid, "name": str(wid)}, "floating": False, "monitor": index[name],
                "class": "app", "title": "", "pid": 0, "xwayland": False, "pinned": False, "fullscreen": 0,
            })
    urgent = next(c["address"][2:] for c in clients if c["workspace"]["id"] == URGENT)
    return {
        "status": {"configProvider": "lua", "backend": "drm"},
        "monitors": MONITORS, "workspaces": workspaces, "clients": clients,
        "activeworkspace": next(w for w in workspaces if w["id"] == 2),
        "workspacerules": [], "urgent": urgent,
    }


class Server(threading.Thread):
    """A Unix socket server, one thread per connection."""

    def __init__(self, path, handle):
        super().__init__(daemon=True)
        self.server = socket.socket(socket.AF_UNIX)
        self.server.bind(str(path))
        self.server.listen(16)
        self.server.settimeout(0.1)
        self.handle = handle
        self.stopping = threading.Event()

    def run(self):
        while not self.stopping.is_set():
            try:
                connection, _ = self.server.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            threading.Thread(target=self.handle, args=(connection, self.stopping), daemon=True).start()

    def stop(self):
        self.stopping.set()
        self.server.close()


def fake_hyprland(directory):
    """Hyprland's request and event sockets, answering with the desk above."""
    state = hyprland_state()

    def requests(connection, stopping):
        with connection:
            request = connection.recv(65536).decode(errors="replace").strip()
            body = request[2:] if request.startswith("j/") else request
            reply = state.get(body) if body in state and body != "urgent" else None
            connection.sendall(json.dumps(reply).encode() if reply is not None else b"ok")

    def events(connection, stopping):
        with connection:
            # After the first snapshot, a window asks for attention.
            time.sleep(1)
            try:
                connection.sendall(f"urgent>>{state['urgent']}\n".encode())
            except OSError:
                return
            stopping.wait()

    directory.mkdir(parents=True)
    servers = [Server(directory / ".socket.sock", requests), Server(directory / ".socket2.sock", events)]
    for server in servers:
        server.start()
    return servers



def panel_fixture(panel):
    """The hyprmoncfg panel's preview fixture, from its checkout.

    Its daemon serves the same desk as MONITORS: the workspace plan this
    widget reads and the editor's state the planner reads. Its stand-in
    commands answer as a machine with hyprmoncfg running and both plugins
    enabled."""
    spec = importlib.util.spec_from_file_location("hyprmoncfg_preview", panel / "tools/render-preview.py")
    module = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True
    spec.loader.exec_module(module)
    status, editor = module.documents()
    hyprland = {(m["name"], m["make"], m["model"], m["serial"]) for m in MONITORS}
    daemon = {(m["name"], m["make"], m["model"], m["serial"]) for m in status["monitors"]}
    if hyprland != daemon:
        sys.exit("The panel's preview desk no longer matches MONITORS:\n%s\n%s" % (sorted(hyprland), sorted(daemon)))
    plan = {row["output_name"]: [int(w) for w in row["workspaces"]] for row in status["workspace_plan"]}
    if plan != PLAN:
        sys.exit("The panel's preview plan no longer matches PLAN: %s" % plan)
    # hyprmoncfg reports per_display_workspaces only while the active
    # profile uses the Per display strategy (appstatus/status.go). This desk's
    # is Sequential, so the widget groups the numbers by screen.
    status.pop("per_display_workspaces", None)
    return module, status, editor


# ---- The harness.

def monitor_scale():
    monitors = json.loads(subprocess.check_output(["hyprctl", "monitors", "-j"]))
    focused = next((m for m in monitors if m.get("focused")), monitors[0])
    return focused["name"], float(focused["scale"])


def theme_colors(theme):
    colors = {}
    for line in (THEMES / theme / "colors.toml").read_text().splitlines():
        m = re.match(r'\s*([a-z_]+)\s*=\s*"(#[0-9A-Fa-f]{6})"', line)
        if m:
            colors[m.group(1)] = m.group(2)
    return colors


def fake_home(work, theme):
    """A HOME whose current theme is a stock one, rendered from templates."""
    home = Path(tempfile.mkdtemp(prefix=f"home-{theme}.", dir=work))
    state = home / ".local/state/omarchy/current"
    (state / "next-theme").mkdir(parents=True)
    (home / ".config").symlink_to(Path.home() / ".config")
    (home / ".local/share").symlink_to(Path.home() / ".local/share")
    for name in ("colors.toml", "shell.toml"):
        if (THEMES / theme / name).exists():
            shutil.copy(THEMES / theme / name, state / "next-theme" / name)
    subprocess.run([str(OMARCHY / "bin/omarchy-theme-set-templates")], check=True,
                   env=dict(os.environ, HOME=str(home), OMARCHY_PATH=str(OMARCHY)))
    if (THEMES / theme / "shell.toml").exists():
        shutil.copy(THEMES / theme / "shell.toml", state / "next-theme/shell.toml")
    (state / "next-theme").rename(state / "theme")
    return home


def quiet_ui(source, target):
    """The shell's Ui, with the planner's layer never taking the keyboard.

    The real planner primes exclusive keyboard focus when it opens. Here it
    is opened by the harness on a live desktop, so it must leave the keyboard
    where it is, and must not put click-catching layers on other outputs.
    Nothing it draws changes."""
    shutil.copytree(source, target)
    path = target / "KeyboardPanel.qml"
    text = path.read_text()
    edits = [
        (r"WlrLayershell\.keyboardFocus: open && !yielding(\n\s+[?:][^\n]*)*",
         "WlrLayershell.keyboardFocus: WlrKeyboardFocus.None"),
        (r"model: root\.open && !root\.yielding \? Quickshell\.screens : \[\]", "model: []"),
    ]
    for pattern, replacement in edits:
        text, count = re.subn(pattern, replacement, text)
        if count == 0:
            sys.exit("KeyboardPanel.qml changed; update quiet_ui for " + pattern)
    path.write_text(text)


def run(work, theme, shots, scale, panel, settings=None, wallpaper=None):
    """Runs the harness once; returns its output directory and geometries."""
    home = fake_home(work, theme)
    cfg = Path(tempfile.mkdtemp(prefix=f"cfg-{theme}.", dir=work))
    # Socket paths are limited to 108 bytes, so the runtime directory is short.
    runtime = Path(tempfile.mkdtemp(prefix="run.", dir=work))
    runtime.chmod(0o700)
    tools = cfg / "bin"
    tools.mkdir()
    (cfg / "Commons").symlink_to(SHELL.resolve() / "Commons")
    quiet_ui(SHELL.resolve() / "Ui", cfg / "Ui")
    (cfg / "plugin").symlink_to(ROOT)
    (cfg / "panel").symlink_to(panel.resolve())
    module, status, editor = panel_fixture(panel)
    (cfg / "shell.qml").write_text((ROOT / "scripts/preview/shell.qml").read_text())
    for name, body in module.FAKE_TOOLS.items():
        tool = tools / name
        tool.write_text("#!/bin/sh\n" + body + "\n")
        tool.chmod(0o755)
    out = cfg / "out"
    out.mkdir()

    screen, monitor_scale_ = monitor_scale()
    wayland = os.environ.get("WAYLAND_DISPLAY", "wayland-1")
    if not wayland.startswith("/"):
        wayland = os.path.join(os.environ["XDG_RUNTIME_DIR"], wayland)
    env = {key: value for key, value in os.environ.items() if key not in ("DISPLAY",)}
    env.update({
        "HOME": str(home), "XDG_RUNTIME_DIR": str(runtime), "WAYLAND_DISPLAY": wayland,
        "HYPRLAND_INSTANCE_SIGNATURE": "preview", "QT_QPA_PLATFORM": "wayland",
        "PATH": str(tools) + ":" + os.environ.get("PATH", "/usr/bin"),
        "WORKSPACES_PREVIEW_OUT": str(out), "WORKSPACES_PREVIEW_SHOTS": ",".join(shots),
        "WORKSPACES_PREVIEW_WALLPAPER": str(wallpaper or ""), "WORKSPACES_PREVIEW_SCREEN": screen,
        "WORKSPACES_PREVIEW_SETTINGS": json.dumps(settings or {}),
        "QT_SCALE_FACTOR": f"{scale / monitor_scale_:.6f}",
    })
    daemon = module.panel_open.FakeDaemon(runtime / "hyprmoncfgd.sock", status, editor)
    daemon.start()
    servers = fake_hyprland(runtime / "hypr/preview") + [daemon]
    try:
        log = subprocess.run(["timeout", "90s", "quickshell", "-p", str(cfg), "--no-color"],
                             env=env, capture_output=True, text=True)
    finally:
        for server in servers:
            server.stop()
    text = log.stdout + log.stderr
    # A script error in the plugin is a bug even when an image comes out.
    errors = [line for line in text.splitlines()
              if re.search(r"TypeError|ReferenceError|SyntaxError|is not a function|is not defined"
                           r"|not attached to a window|Unable to assign|WORKSPACES-PREVIEW-", line)]
    if errors:
        sys.exit("QML errors while rendering:\n" + "\n".join(errors))
    geometry = {}
    for line in text.splitlines():
        if "WORKSPACES-GEOMETRY " in line:
            data = json.loads(line.split("WORKSPACES-GEOMETRY ", 1)[1])
            geometry[data["name"]] = data
    for shot in shots:
        if not (out / f"{shot}.png").exists():
            sys.exit(f"missing {shot}.png\n{text}")
    return out, geometry


# ---- Composition.

def font(size, weight="Regular"):
    for family in (f"IBM Plex Sans:style={weight}", f"sans:style={weight}"):
        path = subprocess.check_output(["fc-match", "-f", "%{file}", family], text=True)
        if path:
            return ImageFont.truetype(path, size)


def rgb(hex_):
    return tuple(int(hex_[i:i + 2], 16) for i in (1, 3, 5))


def rounded(image, radius, corners=(True, True, True, True)):
    """Rounds the chosen corners: top left, top right, bottom left, bottom right."""
    w, h = image.size
    big = 4  # drawn large and scaled down, for a smooth edge
    mask = Image.new("L", (w * big, h * big), 255)
    draw = ImageDraw.Draw(mask)
    r = radius * big
    spots = ((0, 0), (w * big - r, 0), (0, h * big - r), (w * big - r, h * big - r))
    for on, (x, y), (cx, cy) in zip(corners, spots, ((r, r), (0, r), (r, 0), (0, 0))):
        if on:
            draw.rectangle((x, y, x + r, y + r), fill=0)
            draw.ellipse((x + cx - r, y + cy - r, x + cx + r, y + cy + r), fill=255)
    image = image.convert("RGBA")
    image.putalpha(mask.resize((w, h), Image.LANCZOS))
    return image


def shadow(canvas, box, radius, blur, opacity):
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).rounded_rectangle(box, radius, fill=(0, 0, 0, int(255 * opacity)))
    canvas.alpha_composite(layer.filter(ImageFilter.GaussianBlur(blur)))


def backdrop(wallpaper, colors, W, H):
    """The wallpaper, cover-cropped, blurred and sunk toward the background."""
    canvas = Image.open(wallpaper).convert("RGB")
    scale = max(W / canvas.width, H / canvas.height)
    canvas = canvas.resize((round(canvas.width * scale), round(canvas.height * scale)), Image.LANCZOS)
    left, top = (canvas.width - W) // 2, (canvas.height - H) // 2
    canvas = canvas.crop((left, top, left + W, top + H)).filter(ImageFilter.GaussianBlur(40))
    return Image.blend(canvas, Image.new("RGB", (W, H), rgb(colors["background"])), 0.72).convert("RGBA")


def hero(work, panel):
    """The bar on a desktop, the planner open beneath it, under a title."""
    wallpaper = THEMES / HERO_THEME / "backgrounds" / HERO_WALLPAPER
    out, geometry = run(work, HERO_THEME, ["desktop"], HERO_SCALE, panel, wallpaper=wallpaper)
    g = geometry["desktop"]
    s = HERO_SCALE
    desk = Image.open(out / "desktop.png").convert("RGBA")
    card = Image.open(out / "desktop-card.png").convert("RGBA")
    desk.alpha_composite(card, (round(g["card"]["x"] * s), round(g["card"]["y"] * s)))

    W, H, left, top = 2560, 1600, 180, 360
    colors = theme_colors(HERO_THEME)
    canvas = backdrop(wallpaper, colors, W, H)

    # The screen's top left corner: the left part of the bar and the planner.
    view = desk.crop((0, 0, W - left, H - top))
    view = rounded(view, 30, (True, False, False, False))
    shadow(canvas, (left, top, W + 60, H + 60), 30, 36, 0.55)
    canvas.alpha_composite(view, (left, top))

    draw = ImageDraw.Draw(canvas)
    draw.text((left, 118), TITLE, font=font(92, "SemiBold"), fill=rgb(colors["foreground"]))
    draw.text((left + 4, 236), TAGLINE, font=font(40), fill=rgb(colors["foreground"]) + (170,))
    return canvas.convert("RGB")


def bar_strip(work, panel):
    """The grouped numbers alone in several themes, each on its bar, enlarged."""
    rows = []
    for theme, settings, label in BAR_ROWS:
        out, _ = run(work, theme, ["bar"], BAR_SCALE, panel, settings)
        rows.append((label, Image.open(out / "bar.png").convert("RGBA"), theme_colors(theme)))
    zoom, pad, gap, label_h = 2, 64, 36, 60
    width = max(r[1].width for r in rows) * zoom + 2 * pad + 2 * 48
    height = pad + sum(label_h + r[1].height * zoom + 2 * 18 for r in rows) + gap * (len(rows) - 1) + pad
    base = theme_colors(HERO_THEME)
    canvas = Image.new("RGBA", (width, height), tuple(max(0, c - 8) for c in rgb(base["background"])) + (255,))
    draw = ImageDraw.Draw(canvas)
    label_font = font(30)
    y = pad
    for label, image, colors in rows:
        draw.text((pad, y), label, font=label_font, fill=rgb(base["foreground"]) + (190,))
        y += label_h
        big = image.resize((image.width * zoom, image.height * zoom), Image.NEAREST)
        bar = Image.new("RGBA", (width - 2 * pad, big.height + 36), rgb(colors["background"]) + (255,))
        bar.alpha_composite(big, (48, 18))
        canvas.alpha_composite(rounded(bar, 14), (pad, y))
        y += bar.height + gap
    return canvas.convert("RGB")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--keep", help="keep the work directory here")
    parser.add_argument("--only", choices=["hero", "bar"], action="append")
    parser.add_argument("--panel", type=Path, default=PANEL, help="a crmne/omarchy-hyprmoncfg checkout")
    args = parser.parse_args()
    work = Path(tempfile.mkdtemp(prefix="wsp."))
    try:
        commit = subprocess.run(["git", "-C", str(args.panel), "rev-parse", "--short", "HEAD"],
                                capture_output=True, text=True).stdout.strip()
        print(f"hyprmoncfg panel from {args.panel} at {commit or 'an unknown commit'}")
        jobs = {"hero": ("preview.png", hero), "bar": ("preview-bar.png", bar_strip)}
        for key in args.only or jobs:
            name, make = jobs[key]
            image = make(work, args.panel)
            image.save(ROOT / name, optimize=True)
            print(f"{name}: {image.width}x{image.height}")
    finally:
        if args.keep:
            shutil.copytree(work, args.keep, dirs_exist_ok=True, symlinks=True,
                            ignore=shutil.ignore_patterns("*.sock"))
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
