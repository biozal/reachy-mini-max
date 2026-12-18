"""Max's self-awareness: the computer he runs on, and how he himself is built.

Two tools for the brain (max/tools.py):
  system_status  live numbers: CPU, memory, storage, uptime, the AI models loaded right now
  about_myself   what each part of Max is, which model it uses, what he remembers, his code
Everything is read live from this Mac, so Max never has to guess about himself.
"""
from __future__ import annotations

import json
import os
import platform
import subprocess
import time
from pathlib import Path

from . import config

ROOT = Path(__file__).resolve().parent.parent
GB = 1024 ** 3


def _sysctl(name: str) -> str:
    try:
        return subprocess.run(["sysctl", "-n", name], capture_output=True, text=True, timeout=2).stdout.strip()
    except Exception:
        return ""


def _machine() -> dict:
    """Mac model, chip, cores and memory (static)."""
    if platform.system() != "Darwin":
        return {"system": f"{platform.system()} {platform.release()}", "cpu_cores": os.cpu_count()}
    perf, eff = _sysctl("hw.perflevel0.physicalcpu"), _sysctl("hw.perflevel1.physicalcpu")
    model = _sysctl("hw.model")
    try:   # friendly name, e.g. "Mac Studio"
        sp = subprocess.run(["system_profiler", "SPHardwareDataType", "-json"], capture_output=True, text=True, timeout=5)
        model = json.loads(sp.stdout)["SPHardwareDataType"][0].get("machine_name", model)
    except Exception:
        pass
    return {"computer": model, "chip": _sysctl("machdep.cpu.brand_string"),
            "cpu_cores": f"{_sysctl('hw.ncpu')} ({perf} performance + {eff} efficiency)" if perf else _sysctl("hw.ncpu"),
            "memory_total_gb": round(int(_sysctl("hw.memsize") or 0) / GB),
            "macos": platform.mac_ver()[0]}


def _loaded_models() -> list[dict]:
    """Models LM Studio has in memory right now, with their size."""
    lms = Path.home() / ".lmstudio" / "bin" / "lms"
    try:
        out = subprocess.run([str(lms), "ps", "--json"], capture_output=True, text=True, timeout=5).stdout
        return [{"model": m.get("modelKey") or m.get("identifier"), "kind": m.get("type"),
                 "memory_gb": round((m.get("sizeBytes") or 0) / GB, 1), "context_tokens": m.get("contextLength"),
                 "busy": m.get("status") not in (None, "idle")} for m in json.loads(out)]
    except Exception as e:
        return [{"error": f"couldn't ask LM Studio: {e}"}]


def system_status() -> str:
    """Live CPU, memory, storage and model usage on the computer Max runs on."""
    import psutil
    cpu = psutil.cpu_percent(interval=0.5)
    load = os.getloadavg()
    vm = psutil.virtual_memory()
    disk = psutil.disk_usage(str(Path.home()))
    me = psutil.Process()
    with me.oneshot():
        my_cpu = me.cpu_percent(interval=0.3)
        my_mem = me.memory_info().rss
    up = time.time() - psutil.boot_time()
    max_up = time.time() - me.create_time()
    models = _loaded_models()
    return json.dumps({
        **_machine(),
        "cpu_in_use_percent": cpu,
        "load_average_1_5_15_min": [round(x, 1) for x in load],
        "memory_used_gb": round((vm.total - vm.available) / GB, 1),
        "memory_free_gb": round(vm.available / GB, 1),
        "memory_in_use_percent": vm.percent,
        "memory_pressure": _pressure(),
        "storage_total_gb": round(disk.total / GB), "storage_used_gb": round(disk.used / GB),
        "storage_free_gb": round(disk.free / GB), "storage_in_use_percent": disk.percent,
        "computer_up_for": _span(up),
        "max_himself": {"running_for": _span(max_up), "cpu_percent_of_one_core": round(my_cpu),
                        "memory_gb": round(my_mem / GB, 1)},
        "ai_models_loaded": models,
        "ai_models_memory_gb": round(sum(m.get("memory_gb", 0) for m in models), 1),
        "note": "CPU percent is of the whole machine; 'of one core' can go above 100. Judge memory by "
                "memory_pressure, not memory_in_use_percent: macOS keeps spare memory full of cache on purpose.",
    })


def _pressure() -> str:
    """macOS memory pressure: what actually says whether memory is a problem (macOS fills spare
    memory with cache on purpose, so "percent in use" always looks high)."""
    level = _sysctl("kern.memorystatus_vm_pressure_level")
    free = _sysctl("kern.memorystatus_level")
    name = {"1": "normal (no problem)", "2": "warning (memory is getting tight)", "4": "critical (out of memory)"}
    return name.get(level, "unknown") + (f", {free}% of memory free for apps" if free else "")


def _span(seconds: float) -> str:
    d, rem = divmod(int(seconds), 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    return " ".join(p for p in (f"{d} days" if d else "", f"{h} hours" if h else "", f"{m} minutes") if p)


def _git() -> dict:
    try:
        run = lambda *a: subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True, timeout=3).stdout.strip()  # noqa: E731
        return {"version": run("rev-parse", "--short", "HEAD"), "last_change": run("log", "-1", "--format=%cd (%s)", "--date=short")}
    except Exception:
        return {}


def about_myself() -> str:
    """How Max is built: each part, the model behind it, his memory and his code."""
    hermes_on = getattr(config, "HERMES_ENABLED", False)
    parts = {
        "body": "Pollen Robotics Reachy Mini Lite: a head on a 6-motor Stewart platform, a rotating base, "
                "two antennas, a camera, a 4-microphone array and a speaker, connected by USB. "
                "Motor control and kinematics are Pollen's code (partly Rust), run by the robot daemon.",
        "fast_brain": f"{config.LLM_MODEL} in LM Studio: answers every normal conversation (no thinking delay).",
        "deep_brain": ("Hermes, an agent running on google/gemma-4-31b-qat, for long or complicated jobs (ask_hermes)."
                       if hermes_on else "not enabled"),
        "hearing": f"Silero VAD notices speech; {config.WHISPER_MODEL} (Whisper, via Apple MLX on the GPU) "
                   "turns it into text; your name 'Max' wakes him.",
        "voice": f"Kokoro text-to-speech (82M parameters, ONNX), preset '{config.VOICE_PRESET}', plus droid "
                 "bee-boops and bee-boop songs synthesized in code.",
        "knowing_voices": "SpeechBrain ECAPA-TDNN voiceprints (192 numbers per sample; no recordings kept).",
        "eyes": ("Apple Vision (built into macOS) follows faces and bodies and measures head angle; "
                 if getattr(config, "FACE_VISION", False) else "")
                + "YuNet finds faces and SFace recognises them (on the Apple Neural Engine via CoreML).",
        "memory": f"SQLite with sqlite-vec (vectors) and FTS5 (words); {config.EMBED_MODEL} turns text into "
                  "768-number meaning vectors. Facts learned from conversations are saved automatically "
                  "after each exchange.",
        "direction": "the mic array reports where a voice comes from; his head turns to it, then locks on to faces.",
    }
    try:
        from .memory import get_memory
        memory = get_memory().count()
    except Exception as e:
        memory = {"error": str(e)}
    files = sorted((ROOT / "max").glob("*.py"))
    lines = sum(len(p.read_text(errors="ignore").splitlines()) for p in files)
    return json.dumps({
        "name": "Max", "runs_on": "this computer (see system_status), fully local and private",
        "parts": parts,
        "what_i_remember": memory,
        "code": {"language": "Python 3.12", "files": len(files), "lines": lines,
                 "modules": [p.stem for p in files], "repository": "github.com/biozal/reachy-mini-max", **_git()},
        "privacy": "everything runs on this Mac; the internet is used only for weather, sports, news and web lookups.",
    })
