"""Cut a clip to 9:16 with the frame on the person who is speaking.

Usage:
  python reframe.py VIDEO START END OUT.mp4 [--debug PLAN.json]

How it works (no HuggingFace token needed):
  1. A small analysis copy of START..END is made (960 px wide, 8 fps).
  2. Shot changes are found with PySceneDetect.
  3. Faces are found in every analysis frame with MTCNN (facenet-pytorch, weights bundled).
  4. In each shot faces are grouped by position. One face: the crop follows it. Several faces:
     the face whose mouth moves most (mouth motion minus eye-area motion, so head movement
     counts less) is taken as the speaker, decided per 2-second window, with hysteresis so
     the frame does not flicker. No face (b-roll): centre crop.
  5. ffmpeg crops the full-resolution source with a piecewise crop position and scales to
     1080x1920.
"""
import argparse
import json
import os
import subprocess
import tempfile

import cv2
import numpy as np
import torch
from facenet_pytorch import MTCNN
from scenedetect import ContentDetector, detect

FPS = 8
AW = 960  # analysis width
WINDOW = 2.0  # seconds per speaker decision
SWITCH_RATIO = 2.5  # a new speaker must be this much more active to take the frame
# (mouth motion is noisy: a hand-held mic or a hand near the face also moves)


def probe(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height", "-of", "csv=p=0", path],
        capture_output=True, text=True, check=True).stdout.strip().split(",")
    return int(out[0]), int(out[1])


def analysis_copy(video, start, end, tmp, name, vf):
    path = os.path.join(tmp, name)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-ss", str(start), "-to", str(end), "-i", video,
         "-an", "-vf", vf, "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18", path],
        check=True)
    return path


def shots(path, duration):
    # Full frame rate, small size: cut times exact to one frame.
    scenes = detect(path, ContentDetector(threshold=27.0, min_scene_len=8))
    if not scenes:
        return [(0.0, duration)]
    return [(s.get_seconds(), e.get_seconds()) for s, e in scenes]


def detect_faces(path):
    torch.set_num_threads(os.cpu_count() or 4)
    mtcnn = MTCNN(keep_all=True, device="cpu", min_face_size=16, post_process=False)
    cap = cv2.VideoCapture(path)
    frames, grays = [], []
    i = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        boxes, probs, marks = mtcnn.detect(rgb, landmarks=True)
        faces = []
        if boxes is not None:
            for b, p, m in zip(boxes, probs, marks):
                if p is not None and p > 0.985:  # lower scores were cars, chairs, hands
                    faces.append({"box": b.tolist(), "marks": m.tolist()})
        frames.append({"t": i / FPS, "faces": faces})
        grays.append(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY).astype(np.float32))
        i += 1
    return frames, grays


def region(gray, x0, y0, x1, y1):
    h, w = gray.shape
    x0, x1 = int(max(0, x0)), int(min(w, x1))
    y0, y1 = int(max(0, y0)), int(min(h, y1))
    if x1 - x0 < 2 or y1 - y0 < 2:
        return None
    return gray[y0:y1, x0:x1]


def activity(prev, cur, face):
    """Mouth motion minus eye-area motion between two frames, for one face."""
    x0, y0, x1, y1 = face["box"]
    fw, fh = x1 - x0, y1 - y0
    (lx, ly), (rx, ry), _, (mlx, mly), (mrx, mry) = face["marks"]
    my = (mly + mry) / 2
    ey = (ly + ry) / 2
    mouth = (mlx - 0.25 * fw, my - 0.18 * fh, mrx + 0.25 * fw, my + 0.22 * fh)
    eyes = (lx - 0.2 * fw, ey - 0.15 * fh, rx + 0.2 * fw, ey + 0.15 * fh)
    scores = []
    for x_0, y_0, x_1, y_1 in (mouth, eyes):
        a, b = region(prev, x_0, y_0, x_1, y_1), region(cur, x_0, y_0, x_1, y_1)
        if a is None or b is None or a.shape != b.shape:
            return 0.0
        scores.append(float(np.mean(np.abs(a - b))))
    return max(scores[0] - 0.5 * scores[1], 0.0)


def merge_same_person(tracks):
    """Two face groups that (almost) never appear in the same frame are one person who moved
    (leaned, turned), not two people: join them."""
    tracks = list(tracks)
    merged = True
    while merged:
        merged = False
        for a in tracks:
            for b in tracks:
                if a is b:
                    continue
                both = len(set(a["hits"]) & set(b["hits"]))
                if both <= 0.1 * min(len(a["hits"]), len(b["hits"])):
                    for i, face in b["hits"].items():
                        a["hits"].setdefault(i, face)
                    a["x"] = np.mean([(f["box"][0] + f["box"][2]) / 2 for f in a["hits"].values()])
                    tracks.remove(b)
                    merged = True
                    break
            if merged:
                break
    return tracks


def plan(frames, grays, shot_list, duration):
    segments = []  # (t0, t1, centre x as a fraction of the width, reason)
    last_speaker_x = None  # carried across shots: same seat, same person
    for s0, s1 in shot_list:
        idx = [i for i, f in enumerate(frames) if s0 <= f["t"] < s1]
        if not idx:
            continue
        # Group faces in this shot by horizontal position.
        tracks = []  # each: {"x": mean cx, "hits": {frame index: face}}
        for i in idx:
            for face in frames[i]["faces"]:
                cx = (face["box"][0] + face["box"][2]) / 2
                for tr in tracks:
                    if abs(tr["x"] - cx) < 0.08 * AW:
                        tr["hits"][i] = face
                        tr["x"] = np.mean([(f["box"][0] + f["box"][2]) / 2 for f in tr["hits"].values()])
                        break
                else:
                    tracks.append({"x": cx, "hits": {i: face}})
        tracks = merge_same_person(tracks)
        tracks = [t for t in tracks if len(t["hits"]) >= 0.4 * len(idx)]
        # Drop false faces (chair patterns, hands): much smaller than the biggest face.
        if tracks:
            size = {id(t): np.median([f["box"][3] - f["box"][1] for f in t["hits"].values()])
                    for t in tracks}
            biggest = max(size.values())
            tracks = [t for t in tracks if size[id(t)] >= 0.55 * biggest]

        if not tracks:
            segments.append((s0, s1, 0.5, "no face"))
            continue
        if len(tracks) == 1:
            segments.append((s0, s1, tracks[0]["x"] / AW, "one face"))
            continue

        # Several people: choose the speaker per window.
        current = None
        if last_speaker_x is not None:
            near = min(range(len(tracks)), key=lambda k: abs(tracks[k]["x"] / AW - last_speaker_x))
            if abs(tracks[near]["x"] / AW - last_speaker_x) < 0.12:
                current = near
        t = s0
        while t < s1 - 1e-6:
            w1 = min(t + WINDOW, s1)
            if s1 - w1 < WINDOW / 2:  # fold a short tail into this window
                w1 = s1
            win = [i for i in idx if t <= frames[i]["t"] < w1 and i > 0]
            act = []
            for tr in tracks:
                vals = [activity(grays[i - 1], grays[i], tr["hits"][i])
                        for i in win if i in tr["hits"] and (i - 1) in tr["hits"]]
                act.append(np.mean(vals) if vals else 0.0)
            best = int(np.argmax(act))
            if current is None or (best != current and act[best] > SWITCH_RATIO * act[current]):
                current = best
            segments.append((t, w1, tracks[current]["x"] / AW,
                             f"speaker of {len(tracks)} (activity {[round(a, 2) for a in act]})"))
            t = w1
        last_speaker_x = tracks[current]["x"] / AW

    # Merge neighbours with the same position.
    merged = []
    for seg in segments:
        if merged and abs(merged[-1][2] - seg[2]) < 0.01:
            merged[-1] = (merged[-1][0], seg[1], merged[-1][2], merged[-1][3])
        else:
            merged.append(seg)
    if merged:
        merged[0] = (0.0,) + merged[0][1:]
        merged[-1] = merged[-1][:1] + (duration,) + merged[-1][2:]
    return merged


def render(video, start, end, segments, out, src_w, src_h):
    cw = int(round(src_h * 9 / 16)) // 2 * 2
    def x_of(frac):
        return int(min(max(frac * src_w - cw / 2, 0), src_w - cw))
    expr = str(x_of(segments[-1][2]))
    for t0, t1, frac, _ in reversed(segments[:-1]):
        expr = f"if(lt(t\\,{t1:.3f})\\,{x_of(frac)}\\,{expr})"
    vf = f"crop={cw}:{src_h}:{expr}:0,scale=1080:1920,setsar=1"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-ss", str(start), "-to", str(end), "-i", video,
         "-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "aac",
         "-movflags", "+faststart", out], check=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("video")
    p.add_argument("start", type=float)
    p.add_argument("end", type=float)
    p.add_argument("out")
    p.add_argument("--debug", default=None, help="write the crop plan to this JSON file")
    a = p.parse_args()

    src_w, src_h = probe(a.video)
    duration = a.end - a.start
    with tempfile.TemporaryDirectory() as tmp:
        path = analysis_copy(a.video, a.start, a.end, tmp, "faces.mp4", f"fps={FPS},scale={AW}:-2")
        shot_list = shots(analysis_copy(a.video, a.start, a.end, tmp, "shots.mp4", "scale=320:-2"),
                          duration)
        frames, grays = detect_faces(path)
    segments = plan(frames, grays, shot_list, duration)
    if a.debug:
        with open(a.debug, "w") as f:
            json.dump({"shots": shot_list, "segments": segments}, f, indent=2)
    render(a.video, a.start, a.end, segments, a.out, src_w, src_h)
    for t0, t1, frac, why in segments:
        print(f"{t0:6.2f}-{t1:6.2f}  x={frac:.2f}  {why}")
    print(a.out)


if __name__ == "__main__":
    main()
