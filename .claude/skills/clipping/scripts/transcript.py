"""Export the transcript for the user to correct, then apply their corrections.

  python transcript.py export CLIPS_DIR transcript.txt
  python transcript.py apply  CLIPS_DIR transcript_corectat.txt

The text file has one sentence per line, each starting with its time: "[12:01.4] text".
The user may change any words on a line, but must keep the [time] at the start.
"apply" rewrites CLIPS_DIR/words.json (a backup is kept as words.orig.json): a line whose
word count is unchanged keeps each word's timing; otherwise the line's time span is shared
out over the new words in proportion to their length.
"""
import json
import os
import re
import shutil
import sys

LINE_RE = re.compile(r"^\s*\[(\d+):(\d{2}(?:\.\d)?)\]\s*(.*)$")


def stamp(seconds):
    return f"[{int(seconds // 60)}:{seconds % 60:04.1f}]"


def sentences(words):
    out, cur = [], []
    for i, w in enumerate(words):
        cur.append(i)
        if w["word"].rstrip().endswith((".", "?", "!")) or len(cur) >= 30:
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def export(clips_dir, path):
    words = json.load(open(os.path.join(clips_dir, "words.json")))["words"]
    with open(path, "w", encoding="utf-8") as f:
        f.write("# Corectează cuvintele, dar păstrează [minut:secundă] de la începutul fiecărui rând.\n")
        for idx in sentences(words):
            f.write(f"{stamp(words[idx[0]]['start'])} {' '.join(words[i]['word'] for i in idx)}\n")


def apply(clips_dir, path):
    words_path = os.path.join(clips_dir, "words.json")
    backup = os.path.join(clips_dir, "words.orig.json")
    if not os.path.exists(backup):
        shutil.copy(words_path, backup)
    data = json.load(open(backup))
    words = data["words"]
    groups = sentences(words)
    by_stamp = {stamp(words[g[0]]["start"]): g for g in groups}

    edited = {}
    unmatched = []
    for line in open(path, encoding="utf-8"):
        if line.startswith("#") or not line.strip():
            continue
        m = LINE_RE.match(line)
        key = f"[{m.group(1)}:{float(m.group(2)):04.1f}]" if m else None
        if key not in by_stamp:
            unmatched.append(line.strip()[:60])
            continue
        # Romanian: cedilla ş/ţ (old keyboards) -> comma-below ș/ț.
        text = m.group(3).translate(str.maketrans("şţŞŢ", "șțȘȚ"))
        edited[key] = text.split()

    new_words, changed = [], 0
    for g in groups:
        old = [words[i] for i in g]
        new = edited.get(stamp(old[0]["start"]))
        if new is None or new == [w["word"] for w in old]:
            new_words.extend(old)
            continue
        changed += 1
        if len(new) == len(old):
            new_words.extend({**w, "word": t} for w, t in zip(old, new))
            continue
        start, end = old[0]["start"], old[-1]["end"] or old[-1]["start"]
        total = sum(len(t) for t in new) or 1
        t = start
        for token in new:
            dur = (end - start) * len(token) / total
            new_words.append({"word": token, "start": round(t, 3), "end": round(t + dur, 3)})
            t += dur

    data["words"] = new_words
    with open(words_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    print(f"{changed} lines changed")
    if unmatched:
        print(f"{len(unmatched)} lines skipped (time stamp missing or changed):")
        for u in unmatched:
            print("  ", u)


if __name__ == "__main__":
    cmd, clips_dir, path = sys.argv[1:4]
    {"export": export, "apply": apply}[cmd](clips_dir, path)
