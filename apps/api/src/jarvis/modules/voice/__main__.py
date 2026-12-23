"""Voice model management.

    python -m jarvis.modules.voice status      # what is installed / downloaded
    python -m jarvis.modules.voice download    # fetch the configured models (one time)

Sources (official project releases only):
  * speech to text  : Hugging Face  Systran/faster-whisper-<JARVIS_STT_MODEL>   (base.en ≈ 145 MB)
  * text to speech  : Hugging Face  rhasspy/piper-voices <JARVIS_TTS_VOICE>      (medium voice ≈ 63 MB)
  * wake word       : GitHub        dscripka/openWakeWord release assets         (≈ 5 MB)

Models are saved under JARVIS_VOICE_MODEL_DIR (default: <repo>/data/models, which git ignores).
"""

from __future__ import annotations

import argparse
import shutil
import sys

from jarvis.core.config import get_settings
from jarvis.modules.voice.engines import VoiceService


def _status() -> int:
    settings = get_settings()
    print(f"Model folder: {settings.effective_voice_model_dir}")
    for s in VoiceService.from_settings(settings).statuses():
        state = "ready" if s.ready else (s.detail or "not ready")
        print(f"  {s.name:<38} {s.model:<22} {state}")
    return 0


def _download(only: set[str]) -> int:
    settings = get_settings()
    root = settings.effective_voice_model_dir
    root.mkdir(parents=True, exist_ok=True)
    failures = 0

    if "stt" in only:
        try:
            from faster_whisper import download_model

            target = root / "whisper" / settings.stt_model
            print(f"Speech to text: downloading {settings.stt_model} to {target} …")
            download_model(settings.stt_model, output_dir=str(target))
            print("  done")
        except Exception as exc:  # report and continue with the others
            failures += 1
            print(f"  FAILED: {exc}", file=sys.stderr)

    if "tts" in only:
        try:
            from piper_tts.download_voices import download_voice

            target = root / "piper"
            target.mkdir(parents=True, exist_ok=True)
            print(f"Text to speech: downloading voice {settings.tts_voice} to {target} …")
            download_voice(settings.tts_voice, target)
            print("  done")
        except Exception as exc:
            failures += 1
            print(f"  FAILED: {exc}", file=sys.stderr)

    if "wake" in only:
        try:
            from openwakeword.utils import download_models

            target = root / "openwakeword"
            print(f"Wake word: downloading {settings.wake_word} to {target} …")
            download_models([settings.wake_word], target_directory=str(target))
            print("  done")
        except Exception as exc:
            failures += 1
            print(f"  FAILED: {exc}", file=sys.stderr)

    _status()
    return 1 if failures else 0


def _remove() -> int:
    root = get_settings().effective_voice_model_dir
    for sub in ("whisper", "piper", "openwakeword"):
        if (root / sub).exists():
            shutil.rmtree(root / sub)
            print(f"Removed {root / sub}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m jarvis.modules.voice", description=__doc__.split("\n\n")[0]
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="show which voice engines are ready")
    dl = sub.add_parser("download", help="download the configured voice models")
    dl.add_argument(
        "--only", choices=["stt", "tts", "wake"], action="append", help="download just one engine"
    )
    sub.add_parser("remove", help="delete downloaded voice models")
    args = parser.parse_args(argv)
    if args.cmd == "status":
        return _status()
    if args.cmd == "download":
        return _download(set(args.only or ["stt", "tts", "wake"]))
    return _remove()


if __name__ == "__main__":
    raise SystemExit(main())
