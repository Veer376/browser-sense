# Seeing: screenshots, contact sheets and video

| You want | Use |
|---|---|
| One moment | `pw screenshot [target] [--output /abs/path.png]` |
| What happened over a few seconds, as one image you can read | `pw observe` |
| A recording for a person to watch | `pw video start`, `pw video stop` |
| The page's text and structure | `pw snapshot` |

Every command prints where it saved the file. Without a path, files go to a temporary folder only the person can read. Existing files are never overwritten.

## Screenshots

```bash
pw screenshot                                     # what is on the screen
pw screenshot --full-page                         # the whole page, from top to bottom
pw screenshot e12 --output ~/Desktop/button.png   # one element, saved where the person finds it
```

When the person asked for the picture, use `--output` and tell them where it is. A screenshot leaves your cursor out.

## Contact sheets

`pw observe` takes timed frames of the page, or of one element, and lays them out in a labelled grid.

```bash
pw observe                                  # 10 seconds, one frame a second
pw observe --click e12 --duration 3s --fps 4    # press it and see what happens
pw observe e12 --duration 20s --every 1s    # one element
pw observe --duration 30s --frames-per-sheet 24 --columns 4
```

- Aim for 8 to 12 frames. They stay large enough to read, and you see the order at a glance.
- When observing one element, `pw observe` scrolls it into view as needed before each frame, even after a click elsewhere. A hidden element gives a "target is not visible" error.
- Each cell shows its frame number and the time it was taken. Frames that would be late are skipped, not taken in a rush.
- If a click opens a new page in the same tab, frame times still count from the start of the observation.
- Defaults: 10 seconds, 1 second apart, at most 120 frames, 24 frames per sheet in 4 columns.
- `--every` and `--fps` are two ways to ask for a rate; use one of them.
- `--output <new or empty folder>` chooses where the result goes. It holds the frames, the sheets and `manifest.json`, which records the timing that was achieved.
- The cursor is in the frames, so you can see where a click went.
- A warning says when the frames are nearly black (protected video often is) or hardly change.

**To see what your own click causes, use `--click`.** It presses the target right after the first frame and takes an extra frame at the end, even for a one-second observation. This frame counts towards `--max-frames`. If you click first and observe afterwards, about two seconds are already gone. `observe` keeps the session busy until it is finished, so other commands wait for it.

**To read what the page said, word for word**, also when the message is gone again, listen while you look:

```bash
pw listen start body --name after --on added,text --debounce 0
pw observe --click e12 --duration 3s --fps 4
pw listen next after --include-self --timeout 3s
```

To watch something longer than one click, such as typing, start it with a delay and then observe:

```bash
pw eval "() => { setTimeout(() => startTheAnimation(), 2500) }"
pw observe --duration 5s --fps 4
```

## Video

Practise the steps first. Then record them in **one** shell command, because every pause between two commands is in the video too:

```bash
pw video start /abs/path/demo.webm --size 1280x720 && pw click e12 && pw replace e7 "Asha" --submit; pw video stop
```

The recording is a `.webm` file and shows your cursor as it moves. `pw video chapter "Checkout"` adds a title card. If `video start` says a file does not exist, run `pw setup` once: it installs the encoder.

Quote paths with spaces or parentheses in your shell, for example `pw video start "Demo (1).webm"`.
`pw video start "~/demo.webm"` records in your home folder and refuses to overwrite an existing video.
`pw video stop` prints the full path of each saved recording.

In the person's own Chrome, a video needs the page in front. Tell them, and open it with `pw open --headed` first. Behind their page, it records almost nothing. Screenshots and `pw observe` work there too.

You cannot watch the video yourself. To check a movement, use `pw observe` on the page.
