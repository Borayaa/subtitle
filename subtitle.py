#!/usr/bin/env python3
"""Live subtitles for whatever the computer is playing.

Records the default speaker output (not the microphone), turns speech into text on this
machine with SenseVoice, and shows it in a click-through bar at the bottom of the screen.
Nothing is sent over the network and no audio is saved.

Start it again while it runs to turn it off.
Settings: ~/.config/subtitle/config.json (see DEFAULTS below).
"""
import json
import subprocess
import sys
import threading
import time
import unicodedata
from ctypes import CDLL
from pathlib import Path

CDLL("libgtk4-layer-shell.so")  # must load before GTK connects to Wayland

import cairo  # noqa: E402
import gi  # noqa: E402
import numpy as np  # noqa: E402
import sherpa_onnx  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gio, GLib, Gtk, Gtk4LayerShell as LayerShell  # noqa: E402

HERE = Path(__file__).resolve().parent
MODELS = HERE / "models"
CONFIG_FILE = Path.home() / ".config/subtitle/config.json"
DEFAULTS = {
    "language": "auto",  # auto, en, ja, zh, ko or yue
    "font_size": 22,  # points
    "bottom_margin": 60,  # pixels from the bottom edge of the screen
    "max_chars": 90,  # longest text shown at once (wide CJK characters count as 2)
    "hide_after": 4.0,  # seconds of silence before the bar disappears
}

RATE = 16000
VAD_WINDOW = 512
PARTIAL_EVERY = 0.25  # seconds between refreshes of the sentence being spoken


def load_config():
    try:
        return {**DEFAULTS, **json.loads(CONFIG_FILE.read_text())}
    except (OSError, ValueError):
        return dict(DEFAULTS)


def tail(text, limit):
    """The end of text that fits in limit columns, cut at a word where possible."""
    width = 0
    for i in range(len(text) - 1, -1, -1):
        width += 2 if unicodedata.east_asian_width(text[i]) in "WF" else 1
        if width > limit:
            cut = text[i + 1:]
            space = cut.find(" ")
            return "…" + (cut[space + 1:] if 0 <= space < 15 else cut)
    return text


class Listener(threading.Thread):
    """Reads speaker audio and calls show(previous_sentence, current_sentence)."""

    def __init__(self, cfg, show):
        super().__init__(daemon=True)
        self.show = show
        self.parec = None
        self.recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=str(MODELS / "model.int8.onnx"),
            tokens=str(MODELS / "tokens.txt"),
            language="" if cfg["language"] == "auto" else cfg["language"],
            use_itn=True,
            num_threads=2,
        )
        vad = sherpa_onnx.VadModelConfig()
        vad.silero_vad.model = str(MODELS / "silero_vad.onnx")
        vad.silero_vad.threshold = 0.5
        vad.silero_vad.min_silence_duration = 0.35
        vad.silero_vad.min_speech_duration = 0.25
        vad.silero_vad.max_speech_duration = 10  # cut long speech, so text keeps moving
        vad.sample_rate = RATE
        self.vad = sherpa_onnx.VoiceActivityDetector(vad, buffer_size_in_seconds=60)

    def transcribe(self, samples):
        stream = self.recognizer.create_stream()
        stream.accept_waveform(RATE, samples)
        self.recognizer.decode_stream(stream)
        return stream.result.text.strip()

    def run(self):
        # @DEFAULT_MONITOR@ is "what the default output device is playing".
        self.parec = subprocess.Popen(
            ["parec", "--device=@DEFAULT_MONITOR@", "--format=s16le", f"--rate={RATE}",
             "--channels=1", "--latency-msec=100", "--client-name=Subtitle"],
            stdout=subprocess.PIPE)
        buffer = np.zeros(0, dtype=np.float32)
        offset = 0
        speaking = False
        last_partial = 0.0
        previous = ""
        chunk_bytes = RATE // 10 * 2  # 0.1 s of 16-bit samples

        while True:
            data = self.parec.stdout.read(chunk_bytes)
            if not data:
                break
            samples = np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768
            buffer = np.concatenate([buffer, samples])

            while offset + VAD_WINDOW <= len(buffer):
                self.vad.accept_waveform(buffer[offset:offset + VAD_WINDOW])
                offset += VAD_WINDOW
                if not speaking and self.vad.is_speech_detected():
                    speaking = True
                    last_partial = time.monotonic()

            if not speaking and len(buffer) > 10 * VAD_WINDOW:
                # Silence: keep only a short lead-in, so the first word is not clipped.
                drop = len(buffer) - 10 * VAD_WINDOW
                buffer = buffer[drop:]
                offset -= drop

            if speaking and time.monotonic() - last_partial > PARTIAL_EVERY:
                text = self.transcribe(buffer)
                if text:
                    self.show(previous, text)
                last_partial = time.monotonic()

            while not self.vad.empty():
                text = self.transcribe(np.array(self.vad.front.samples, dtype=np.float32))
                self.vad.pop()
                if text:
                    self.show(previous, text)
                    previous = text
                buffer = np.zeros(0, dtype=np.float32)
                offset = 0
                speaking = False

    def stop(self):
        if self.parec:
            self.parec.terminate()


class Subtitle(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="dev.boraya.Subtitle", flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.cfg = load_config()
        self.window = None
        self.listener = None
        self.hide_timer = 0

    def do_activate(self):
        if self.window:  # started a second time: turn off
            self.notify("Subtitles off")
            self.quit()
            return
        self.hold()

        css = Gtk.CssProvider()
        css.load_from_string(f"""
            window.subtitle {{ background: transparent; }}
            window.subtitle label {{
                background: rgba(0, 0, 0, 0.72); color: white; border-radius: 12px;
                padding: 8px 18px; font-size: {int(self.cfg['font_size'])}pt; font-weight: 600;
            }}""")
        win = Gtk.Window(application=self)
        win.add_css_class("subtitle")
        Gtk.StyleContext.add_provider_for_display(win.get_display(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        LayerShell.init_for_window(win)
        LayerShell.set_namespace(win, "subtitle")
        LayerShell.set_layer(win, LayerShell.Layer.OVERLAY)
        LayerShell.set_anchor(win, LayerShell.Edge.BOTTOM, True)
        LayerShell.set_margin(win, LayerShell.Edge.BOTTOM, int(self.cfg["bottom_margin"]))
        LayerShell.set_keyboard_mode(win, LayerShell.KeyboardMode.NONE)

        self.label = Gtk.Label(justify=Gtk.Justification.CENTER, use_markup=True)
        win.set_child(self.label)
        # Clicks pass through to whatever is underneath.
        win.connect("realize", lambda w: w.get_surface().set_input_region(cairo.Region()))
        win.present()
        win.set_visible(False)
        self.window = win

        self.listener = Listener(self.cfg, lambda prev, cur: GLib.idle_add(self.show_text, prev, cur))
        self.listener.start()
        self.notify("Subtitles on", "Open Subtitle again to turn them off.")

    def show_text(self, previous, current):
        limit = int(self.cfg["max_chars"])
        lines = []
        if previous and previous != current:
            lines.append(f'<span alpha="60%">{GLib.markup_escape_text(tail(previous, limit))}</span>')
        lines.append(GLib.markup_escape_text(tail(current, limit)))
        self.label.set_markup("\n".join(lines))
        self.window.set_visible(True)
        if self.hide_timer:
            GLib.source_remove(self.hide_timer)
        self.hide_timer = GLib.timeout_add(int(self.cfg["hide_after"] * 1000), self.hide)
        return False

    def hide(self):
        self.hide_timer = 0
        self.window.set_visible(False)
        return False

    def notify(self, title, body=""):
        subprocess.Popen(["notify-send", "-t", "2000", "-a", "Subtitle", title, body])

    def do_shutdown(self):
        if self.listener:
            self.listener.stop()
        Gtk.Application.do_shutdown(self)


if __name__ == "__main__":
    sys.exit(Subtitle().run(sys.argv))
