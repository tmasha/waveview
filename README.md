# waveview

Simple waveform analysis tool. Drop an audio file on the window and it shows the
waveform: **time on the x axis, volume on the y axis**, one lane per channel.
This project was inspired by [Spek](https://github.com/alexkay/spek), but draws a
waveform instead of a spectrogram.

![screenshot](docs/screenshot.png)

- Dark blue: peak envelope (min/max per pixel column). Light blue: RMS loudness.
- Y axis is labelled in dBFS. Press **D** to switch between a linear and a
  log (dB) scale; the dB scale makes quiet passages easier to see.
- Reads WAV, FLAC, OGG/Vorbis, Opus, MP3, AIFF and anything else libsndfile supports.

## Run

```bash
pip install -r requirements.txt
```

```bash
python waveview.py [audio-file]
```

| Key      | Action                 |
|----------|------------------------|
| Ctrl+O   | Open a file            |
| Ctrl+S   | Save the view as PNG   |
| D        | Toggle linear / dB     |
| Ctrl+Q   | Quit                   |

The whole file is loaded into memory, so very long recordings (hours) will use a lot of RAM.
