---
name: clipping
description: Turn a long video (podcast, interview, stream, speech) into short vertical 9:16 clips for TikTok, Reels and Shorts. Use when the user asks to clip, cut, find the best moments of, or make shorts from a video, or uploads a long video and wants clips.
---

# Clipping: long video → vertical short clips

Pipeline: get the video → transcribe (WhisperX) → find topic-based clips (ClipsAI) → cut and
crop to 1080×1920 with ffmpeg → hand the files back to the user.

The user usually works from a phone in a Claude Code cloud session. Talk to them in Romanian
unless they write in another language. Send finished clips with the SendUserFile tool.

## 1. Setup (once per session, ~5 minutes, ~8 GB)

```bash
bash .claude/skills/clipping/scripts/setup.sh            # creates ~/clip-venv
```

Skip it if `~/clip-venv/bin/python -c "import clipsai"` already works. Run it in the
background (it takes minutes) and tell the user it is installing.

## 2. Get the video

- **Uploaded file**: use the path of the user's upload. Chat uploads are limited to ~30 MB.
- **Google Drive link** (best for big files from a phone): the user shares the file as
  "Anyone with the link" and sends the link. Download it with
  `curl -sSfL -o input.mp4 "https://drive.usercontent.google.com/download?id=FILE_ID&export=download&confirm=t"`
  (FILE_ID is the part after `/d/` in the link). Tested with a 178 MB file.
- **URL**: `~/clip-venv/bin/yt-dlp -f "bv*[height<=1080]+ba/b" -o "input.%(ext)s" URL`
  YouTube usually blocks downloads from cloud servers (HTTP 403 or "downloaded file is
  empty"). If that happens, say so plainly and ask the user to upload the file instead. Do not
  try to get around the block. Other sites (Twitch, Kick, Vimeo) may work.
- Only download content the user has the right to reuse (their own content, or content they
  have permission to clip).

## 3. Find and cut the clips

```bash
~/clip-venv/bin/python .claude/skills/clipping/scripts/make_clips.py input.mp4 clips/ \
  --model small --min 15 --max 60 [--language ro] [--no-crop]
```

- Output: `clips/clip_XX.mp4` (1080×1920, center crop), `clips/clips.json` with the
  start, end, duration and transcript text of each clip, and `clips/words.json` with the
  timing of every word (used for subtitles).
- Run it in the background: a 25-minute Romanian podcast took ~13 minutes on CPU with
  `--model small`.
- `--model`: `tiny`/`base` are fast; `small` is the default; `medium` is better for Romanian
  but slow on CPU.
- Any language WhisperX can align works, Romanian included. The script lifts ClipsAI's old
  10-language list, and for non-English audio it swaps ClipsAI's English-only topic model
  for `paraphrase-multilingual-mpnet-base-v2`.
- ClipsAI returns clips at several levels, so some clips overlap or contain others. Pick the
  best ones when reviewing; do not present all of them as equal.
- `--max 60` for Shorts/Reels; `--max 180` for TikTok long clips.
- ClipsAI splits by **topic change** in the transcript. It works best on talk-heavy content.
  For gameplay or music it finds little; cut manually with ffmpeg at the times the user gives.
- Neighbouring clips can overlap by a sentence. Trim with ffmpeg if the user minds.

## 4. Review with the user

Show a short list built from `clips.json`: number, start–end, duration, first ~15 words of
the text. Point out the strongest hooks. Ask which clips to keep before doing extra work
(subtitles, posting).

## 5. Subtitles

```bash
~/clip-venv/bin/python .claude/skills/clipping/scripts/add_subtitles.py input.mp4 clips/ \
  --clips 3,7,15 [--style tiktok|classic] [--words 3]
```

- Writes `clips/clip_XX_sub.mp4`. `tiktok` (default): 3 words at a time, bold capitals with
  outline, the spoken word in yellow. `classic`: one line at the bottom.
- Automatic transcription makes mistakes, especially in Romanian and with accents. Let the
  user correct the text before rendering:
  `python3 .claude/skills/clipping/scripts/transcript.py export clips/ transcript.txt`
  gives one sentence per line as `[mm:ss.s] text`. Send it with SendUserFile (a version
  with only the chosen clips' lines, under `# ...` headings, is easier on a phone). When the
  user sends it back, run `transcript.py apply clips/ corrected.txt`; it updates
  `words.json` (backup in `words.orig.json`) and reports lines it could not match.
- About 8 seconds per 30-second clip.

## 6. Manual cut (when the user gives times)

```bash
ffmpeg -ss 00:01:20 -to 00:01:50 -i input.mp4 \
  -vf "crop=ih*9/16:ih,scale=1080:1920" -c:v libx264 -preset veryfast -c:a aac clip.mp4
```

## Not set up yet

- **Speaker-tracking crop** (`clipsai.resize`) needs a HuggingFace token and accepted
  pyannote model terms. It is untested here. Use the center crop until the user provides a
  token through the session's credential form, never pasted into chat.
- **Posting** with Postiz (gitroomhq/postiz-app) through its MCP server needs a Postiz
  account and API key. It is not connected yet.

## Known issues

- NLTK refuses to download through the session proxy ("Security Violation ... proxied
  fetch"). `setup.sh` already downloads `punkt` and `punkt_tab` directly. If a new NLTK
  resource is missing, download its zip the same way.
- "Error loading punkt: Security Violation" printed at start-up is harmless once the data
  is in `~/nltk_data`.
