#!/bin/zsh
# One-time setup for Max: Python environment, packages, model files, your profile.
# Safe to re-run: anything already there is skipped.
set -e
cd "$(dirname "$0")/.."

command -v uv >/dev/null || { echo "Please install uv first: brew install uv"; exit 1; }

if [ ! -d .venv ]; then
  echo "→ Creating Python 3.12 environment (.venv)…"
  uv venv --python 3.12 .venv
fi
echo "→ Installing packages…"
uv pip install --python .venv/bin/python -r requirements.txt

mkdir -p models data
fetch() {  # fetch URL FILE
  if [ ! -s "models/$2" ]; then echo "→ Downloading $2…"; curl -L --fail -o "models/$2" "$1"; fi
}
fetch https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx kokoro-v1.0.onnx
fetch https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin voices-v1.0.bin
fetch https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx face_detection_yunet_2023mar.onnx
fetch https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx face_recognition_sface_2021dec.onnx

echo "→ Fetching Whisper and the voice-recognition model (Hugging Face)…"
.venv/bin/python - <<'PY'
from huggingface_hub import snapshot_download
snapshot_download("mlx-community/whisper-large-v3-turbo")
from speechbrain.inference.speaker import EncoderClassifier
EncoderClassifier.from_hparams(source="speechbrain/spkrec-ecapa-voxceleb",
                               savedir="models/spkrec-ecapa-voxceleb", run_opts={"device": "cpu"})
PY

if [ ! -f max/profile.py ]; then
  cp max/profile_example.py max/profile.py
  echo "→ Created max/profile.py: edit it with your name, home town and teams (it's git-ignored)."
fi
echo "→ Building Max's memory database (data/max.db)…"
.venv/bin/python scripts/init_memory.py || echo "  (run scripts/init_memory.py again once LM Studio is set up)"
echo "✓ Setup done. Next: LM Studio models (see README), then ./run_max.sh"
echo "  Then: .venv/bin/python scripts/interview.py to teach Max about you."
echo "  Optional: ./scripts/schedule_backup.sh to back up Max's memory every day."
