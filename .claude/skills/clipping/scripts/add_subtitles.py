"""Burn TikTok-style subtitles into clips made by make_clips.py.

Usage:
  python add_subtitles.py VIDEO CLIPS_DIR [--clips 0,2,5] [--words 3] [--style tiktok|classic]

Reads CLIPS_DIR/clips.json and CLIPS_DIR/words.json, writes CLIPS_DIR/clip_XX_sub.mp4.
To fix transcription mistakes first, edit the "word" values in words.json.
Subtitles are rendered from the original VIDEO so the clip is encoded only once.
"""
import argparse
import json
import os
import subprocess

HIGHLIGHT = "&H0000FFFF&"  # yellow (ASS colours are &HAABBGGRR&)
WHITE = "&H00FFFFFF&"


def ts(seconds):
    seconds = max(seconds, 0)
    h = int(seconds // 3600)
    m = int(seconds % 3600 // 60)
    s = seconds % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def esc(text):
    return text.replace("\\", "\\\\").replace("{", "(").replace("}", ")")


def build_ass(words, start, end, group_size, style):
    clip_words = [w for w in words if start <= w["start"] < end]
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: tiktok,DejaVu Sans,82,{WHITE},{WHITE},&H00000000&,&H80000000&,-1,0,0,0,100,100,0,0,1,7,3,2,60,60,620,1
Style: classic,DejaVu Sans,56,{WHITE},{WHITE},&H00000000&,&H80000000&,-1,0,0,0,100,100,0,0,1,4,2,2,60,60,220,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = []
    if style == "classic":
        group_size = 8
    groups = [clip_words[i:i + group_size] for i in range(0, len(clip_words), group_size)]
    for gi, g in enumerate(groups):
        g_end = groups[gi + 1][0]["start"] if gi + 1 < len(groups) else g[-1]["end"] or end
        g_end = min(g_end, end)
        if style == "classic":
            text = esc(" ".join(w["word"] for w in g))
            lines.append(f"Dialogue: 0,{ts(g[0]['start'] - start)},{ts(g_end - start)},classic,,0,0,0,,{text}")
            continue
        # One event per word: the whole group is shown, the spoken word is yellow.
        for wi, w in enumerate(g):
            w_start = w["start"]
            w_end = g[wi + 1]["start"] if wi + 1 < len(g) else g_end
            parts = []
            for wj, other in enumerate(g):
                word = esc(other["word"].upper())
                parts.append(f"{{\\c{HIGHLIGHT}}}{word}{{\\c{WHITE}}}" if wj == wi else word)
            lines.append(
                f"Dialogue: 0,{ts(w_start - start)},{ts(w_end - start)},tiktok,,0,0,0,,{' '.join(parts)}"
            )
    return header + "\n".join(lines) + "\n"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("video")
    p.add_argument("clips_dir")
    p.add_argument("--clips", default=None, help="comma-separated clip numbers; default all")
    p.add_argument("--words", type=int, default=3, help="words on screen at once (tiktok style)")
    p.add_argument("--style", choices=["tiktok", "classic"], default="tiktok")
    p.add_argument("--no-crop", action="store_true")
    a = p.parse_args()

    clips = json.load(open(os.path.join(a.clips_dir, "clips.json")))
    words = json.load(open(os.path.join(a.clips_dir, "words.json")))["words"]
    wanted = range(len(clips)) if a.clips is None else [int(x) for x in a.clips.split(",")]

    crop = "scale=-2:1080" if a.no_crop else "crop=ih*9/16:ih,scale=1080:1920"
    for i in wanted:
        c = clips[i]
        ass_path = os.path.join(a.clips_dir, f"clip_{i:02d}.ass")
        with open(ass_path, "w", encoding="utf-8") as f:
            f.write(build_ass(words, c["start"], c["end"], a.words, a.style))
        out = os.path.join(a.clips_dir, f"clip_{i:02d}_sub.mp4")
        ass_filter = "ass=" + ass_path.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
        reframed = os.path.join(a.clips_dir, f"clip_{i:02d}_reframe.mp4")
        if os.path.exists(reframed):
            # Speaker-framed clip from reframe.py: already 1080x1920 and cut, only add text.
            cmd = ["-i", reframed, "-vf", ass_filter]
        else:
            cmd = ["-ss", str(c["start"]), "-to", str(c["end"]), "-i", a.video,
                   "-vf", f"{crop},{ass_filter}"]
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", *cmd, "-c:v", "libx264", "-preset", "veryfast",
             "-crf", "20", "-c:a", "aac", "-movflags", "+faststart", out],
            check=True,
        )
        print(out)


if __name__ == "__main__":
    main()
