# `data/` — optional local media libraries

This folder holds **your** media libraries for MEGA CONTENT STUDIO NEO. Nothing in
here is required to run the app; every library is optional and a project's own
`assets/<kind>/` folder overrides a file with the same name from here.

| Folder | Used for |
| --- | --- |
| `data/luts/` | Colour grading LUT files (`.cube`, etc.) applied during rendering. |
| `data/music/` | Music beds for background scoring. |
| `data/sfx/` | Sound effects (swooshes, pops, transitions). |
| `data/meme/` | Meme sound drops. |
| `data/voices/` | Reusable voice clips / voiceover samples. |
| `data/broll/` | Global B-roll and overlay visuals (images and video clips). |
| `data/models/` | Face-detection models, downloaded on demand (see below). |

## Nothing here is committed to git

Everything under `data/` is **gitignored** (except this README and the
`.gitkeep` placeholder). Media files are excluded to avoid copyright problems
and to keep the repository small. Your files stay on your disk and keep working
locally; they are simply never pushed to GitHub.

## How to populate the folders

1. Drop your own licensed/royalty-free files into the matching folder, e.g.
   `data/music/my-track.mp3`, `data/sfx/whoosh.wav`, `data/broll/cutaway.mp4`.
2. Use plain files directly in each folder — sub-folders are not scanned as
   libraries. Hidden files (starting with `.`) are ignored.
3. Recognised audio formats: `.mp3`, `.wav`, `.m4a`, `.aac`, `.ogg`, `.flac`,
   `.opus`. Recognised visual formats: `.png`, `.jpg`, `.jpeg`, `.gif`, `.mp4`,
   `.mov`, `.webm`.

## Folders are created automatically

The app's `ensure_directories()` (in `core.py`) creates the global roots it
needs on startup, so you do not have to make them by hand. You only need to
create a folder yourself if you want to use a library the app does not create
up front.

## Face model (`data/models/`)

The YuNet face-detection model (`face_detection_yunet_2023mar.onnx`) is **not**
bundled with the repository. The app downloads it into `data/models/` on demand
the first time face tracking is used (a Haar cascade fallback is fetched the
same way). That folder is gitignored like the rest of `data/`.
