# subtitle

Live subtitles for the sound your computer plays. It listens to the speaker output (not
the microphone), turns speech into text on this machine, and shows the text in a bar at
the bottom of the screen. Clicks pass through the bar.

- **Start / stop:** open "Subtitle" from the app launcher. Open it again to turn it off.
- **Languages:** English, Japanese, Chinese, Korean and Cantonese, detected automatically.
- **Private:** nothing is sent over the network and no audio is saved.

## Settings

Optional file `~/.config/subtitle/config.json`. Restart Subtitle after a change.

```json
{ "language": "auto", "font_size": 22, "bottom_margin": 60, "max_chars": 90, "hide_after": 4.0 }
```

`language` is `auto`, `en`, `ja`, `zh`, `ko` or `yue`.

## Setup on a new machine

Needs `gtk4`, `gtk4-layer-shell`, `python-gobject`, `pipewire-pulse` (for `parec`) and `uv`.

```sh
uv venv --python /usr/bin/python3 --system-site-packages .venv
uv pip install --python .venv/bin/python sherpa-onnx
```

Put these in `models/`: `model.int8.onnx` and `tokens.txt` from
`sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17`, and `silero_vad.onnx`, all from the
[sherpa-onnx releases page](https://github.com/k2-fsa/sherpa-onnx/releases/tag/asr-models):

```sh
mkdir -p models && cd models
m=sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17
curl -LO https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/$m.tar.bz2
tar xjf $m.tar.bz2 && mv $m/model.int8.onnx $m/tokens.txt . && rm -r $m $m.tar.bz2
curl -LO https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx
```

To start it from the app launcher, save this as `~/.local/share/applications/subtitle.desktop`
and change `/path/to/subtitle` to the folder you cloned:

```ini
[Desktop Entry]
Type=Application
Name=Subtitle
Comment=Live subtitles for the sound your computer plays (open again to turn off)
Exec=/path/to/subtitle/.venv/bin/python /path/to/subtitle/subtitle.py
Icon=media-view-subtitles-symbolic
Terminal=false
Categories=Utility;AudioVideo;
```
