#!/usr/bin/env bash
# Installs the clipping toolchain in a Python venv (default: ~/clip-venv).
# Tested in a Claude Code cloud session (Linux, CPU only, Python 3.13).
set -euo pipefail

VENV="${1:-$HOME/clip-venv}"

if [ ! -x "$VENV/bin/python" ]; then
  python3 -m venv "$VENV"
fi
"$VENV/bin/pip" install -q -U pip
# CPU build of PyTorch first, then ClipsAI + WhisperX (~8 GB in total).
"$VENV/bin/pip" install -q torch torchaudio --index-url https://download.pytorch.org/whl/cpu
"$VENV/bin/pip" install -q clipsai whisperx yt-dlp

# NLTK refuses to download through the session proxy, so fetch its data directly.
mkdir -p "$HOME/nltk_data/tokenizers"
for pkg in punkt punkt_tab; do
  if [ ! -d "$HOME/nltk_data/tokenizers/$pkg" ]; then
    curl -sSfL -o "$HOME/nltk_data/tokenizers/$pkg.zip" \
      "https://raw.githubusercontent.com/nltk/nltk_data/gh-pages/packages/tokenizers/$pkg.zip"
    unzip -q -o "$HOME/nltk_data/tokenizers/$pkg.zip" -d "$HOME/nltk_data/tokenizers"
  fi
done

command -v ffmpeg >/dev/null || echo "WARNING: ffmpeg not found on PATH"
echo "Ready: $VENV"
