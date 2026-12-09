"""Find the best clips in a long video with ClipsAI and export them as vertical 9:16 MP4s.

Usage:
  python make_clips.py VIDEO OUT_DIR [--min 15] [--max 60] [--model small] [--language en]

Writes OUT_DIR/clip_XX.mp4 files plus OUT_DIR/clips.json (start, end, text of each clip).
"""
import argparse
import json
import os
import subprocess

import clipsai.clip.clipfinder as clipfinder_module
import clipsai.transcribe.transcriber as transcriber_module
from clipsai import ClipFinder, Transcriber
from clipsai.clip.text_embedder import TextEmbedder

MULTILINGUAL_EMBEDDER = "paraphrase-multilingual-mpnet-base-v2"


def allow_all_whisperx_languages():
    """ClipsAI hard-codes 10 languages; WhisperX can align many more (ro included)."""
    from whisperx.alignment import DEFAULT_ALIGN_MODELS_HF, DEFAULT_ALIGN_MODELS_TORCH

    langs = sorted(set(DEFAULT_ALIGN_MODELS_HF) | set(DEFAULT_ALIGN_MODELS_TORCH))
    transcriber_module.TranscriberConfigManager.get_valid_languages = lambda self: langs


def use_multilingual_embedder():
    """ClipsAI's topic finder uses an English-only model; swap in a multilingual one."""
    from sentence_transformers import SentenceTransformer

    class MultilingualEmbedder(TextEmbedder):
        def __init__(self):
            self._TextEmbedder__model = SentenceTransformer(MULTILINGUAL_EMBEDDER)

    clipfinder_module.TextEmbedder = MultilingualEmbedder


def main():
    p = argparse.ArgumentParser()
    p.add_argument("video")
    p.add_argument("out_dir")
    p.add_argument("--min", type=float, default=15, help="shortest clip in seconds")
    p.add_argument("--max", type=float, default=60, help="longest clip in seconds")
    p.add_argument("--model", default="small", help="whisper size: tiny, base, small, medium, large-v2")
    p.add_argument("--language", default=None, help="e.g. en, ro; omitted = auto-detect")
    p.add_argument("--no-crop", action="store_true", help="keep the original aspect ratio")
    a = p.parse_args()

    os.makedirs(a.out_dir, exist_ok=True)
    allow_all_whisperx_languages()

    transcriber = Transcriber(model_size=a.model, device="cpu", precision="int8")
    transcription = transcriber.transcribe(audio_file_path=a.video, iso6391_lang_code=a.language)

    # Word timings, for burning in subtitles later (see add_subtitles.py).
    words = [
        {"word": w["word"], "start": w["start_time"], "end": w["end_time"]}
        for w in transcription.get_word_info()
        if w["start_time"] is not None
    ]
    with open(os.path.join(a.out_dir, "words.json"), "w") as f:
        json.dump({"language": transcription.language, "words": words}, f, ensure_ascii=False)

    if transcription.language != "en":
        use_multilingual_embedder()

    clips = ClipFinder(min_clip_duration=a.min, max_clip_duration=a.max).find_clips(
        transcription=transcription
    )

    vf = "scale=-2:1080" if a.no_crop else "crop=ih*9/16:ih,scale=1080:1920"
    results = []
    for i, c in enumerate(clips):
        out = os.path.join(a.out_dir, f"clip_{i:02d}.mp4")
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-ss", str(c.start_time), "-to", str(c.end_time),
             "-i", a.video, "-vf", vf, "-c:v", "libx264", "-preset", "veryfast",
             "-c:a", "aac", out],
            check=True,
        )
        text = " ".join(
            w["word"] for w in transcription.get_word_info()
            if w["start_time"] is not None and c.start_time <= w["start_time"] < c.end_time
        )
        results.append({
            "file": out,
            "start": round(c.start_time, 2),
            "end": round(c.end_time, 2),
            "duration": round(c.end_time - c.start_time, 2),
            "text": text,
        })

    with open(os.path.join(a.out_dir, "clips.json"), "w") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)
    print(json.dumps(results, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
