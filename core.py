#!/usr/bin/env python3
"""core.py — MEGA CONTENT STUDIO NEO foundation layer.

Config tables, the Project system, the Nano-GPT client, ffmpeg/ffprobe wrappers,
hardware-encoder probing, faster-whisper transcription with on-disk caches,
pause/scene analysis, face detection + tracking, PDF/web-search context, TTS,
loudness/QA and the NEO option defaults.

MEGA CONTENT STUDIO NEO — project-based short-form video engine
  Mode 1 (run_viral_mode): the AI finds complete viral moments in a long video.
  Mode 2 (run_short_mode): the whole chosen span becomes one 9:16 short-form edit.
  Editor FX (both modes): full-time / dynamic split screen and AI-planned zooms,
  planned from timecoded 720p screenshots (1 per 2s) plus the word transcript.

The dormant campaign engine (run_whop_mode) still lives in modes.py for extras.

Run:  python main.py [--verbose] [--list-projects] [--new NAME] [--project NAME]
Env:  NANOGPT_API_KEY must be set (no hardcoded key).

Dependency order:  main -> modes -> studio -> core   (core imports no sibling)
"""

import os
import sys
import re
import json
import math
import wave
import copy
import shutil
import base64
import threading
import subprocess
import urllib.parse
import time
from uuid import uuid4

# Core deps are required at import time. faster-whisper is imported lazily in
# load_whisper() so the engine imports on machines without it. Optional deps
# (pypdf / playwright) only serve Whop-mode features and degrade gracefully.
try:
    import requests
    import numpy as np
except ImportError as e:
    print(f"Error: Missing required Python package: {e}")
    print("Install with:")
    print("  pip install -r requirements.txt")
    sys.exit(1)

try:
    from pypdf import PdfReader
    PYPDF_OK = True
except ImportError:
    PYPDF_OK = False

try:
    from playwright.sync_api import sync_playwright
    PLAYWRIGHT_OK = True
except ImportError:
    PLAYWRIGHT_OK = False

VERBOSE = False

# Reasoning-model output terminator (built via concatenation to stay portable
# through editors/pipelines that mangle the literal token).
_REASONING_END = "</" + "think>"

# ================= 1. CONFIGURATION =================
API_KEY = os.getenv("NANOGPT_API_KEY", "").strip()   # REQUIRED — no hardcoded fallback

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ---- PROJECT-ORIENTED LAYOUT (replaces the old flat Raw Clips / Final Clips /
# "Make Whop Content Rewards AUTO" dumping grounds). Every input, asset, cache
# and render now lives inside exactly one project folder:
#
#   projects/<Project Name>/
#       project.json      ← saved project state (restores your last answers)
#       clips/            ← source video(s) you drop in
#       assets/           ← logos / stickers / b-roll images & gifs
#       brief/            ← optional campaign PDFs / notes.txt
#       analysis/         ← CACHE (safe to delete): frames, transcripts, vision
#       renders/          ← finished outputs: <tag>/out.mp4 + .srt + copy.txt
#
PROJECTS_DIR = os.path.join(BASE_DIR, "projects")
DATA_DIR = os.path.join(BASE_DIR, "data")          # global LUTs / music (optional)

# NEW: portable preset files. A preset is a small JSON file that captures
# the full design + AI settings of a render so a user can save "the style
# I use for podcasts" once and load it from the menu on any project.
#   presets/<name>.json           ← shipped & user-saved presets
#   <project>/presets/<name>.json ← per-project overrides (optional)
PRESETS_DIR = os.path.join(BASE_DIR, "presets")

# Sub-folder names inside a project (single source of truth).
P_CLIPS = "clips"
P_ASSETS = "assets"
P_BRIEF = "brief"
P_ANALYSIS = "analysis"
P_RENDERS = "renders"
P_STATE = "project.json"

DEFAULT_TEXT_MODEL = "deepseek/deepseek-v4.1-flash-1017"
VISION_MODEL = "deepseek/deepseek-v4.1-flash-1017"  # Nano-GPT model with vision support

SUPPORTED_EXTS = (".mp4", ".mkv", ".mov", ".webm", ".avi", ".flv", ".m4v")
ASSET_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".mp4", ".mov")

API_URL_MODELS = "https://nano-gpt.com/api/subscription/v1/models"
API_URL_CHAT = "https://nano-gpt.com/api/subscription/v1/chat/completions"

HEADERS = {"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"}

# ASS colors are &H00BBGGRR
COLOR_THEMES = {
    "1": {"name": "Hormozi Gold (Yellow + White)",      "accent": "&H0000FFFF", "primary": "&H00FFFFFF"},
    "2": {"name": "MrBeast Bold (Electric Blue + White)", "accent": "&H00FFBB00", "primary": "&H00FFFFFF"},
    "3": {"name": "Matrix Lime (Neon Green + White)",     "accent": "&H0032FF32", "primary": "&H00FFFFFF"},
    "4": {"name": "Fiery Coral (Orange-Red + White)",     "accent": "&H002266FF", "primary": "&H00FFFFFF"},
    "5": {"name": "Hot Magenta (Neon Pink + White)",      "accent": "&H00FF33FF", "primary": "&H00FFFFFF"},
}

GRADE_FILTER = "eq=saturation=1.15:contrast=1.05"

# ---- Premium constants ----
SHARPEN_FILTER = "unsharp=5:5:0.8:3:3:0.4"
MASTER_CHAIN = ("compand=attacks=0.05:decays=0.25:points=-80/-80|-40/-35|-20/-16|-6/-6:"
                "soft-knee=6:gain=0,loudnorm=I=-16:TP=-1.5:LRA=11")
NOISE_SRC = "anoisesrc=color=brown:amplitude=0.5:seed=42"
BED_VOLUME = 0.04            # ≈ -28 dB room-tone bed level (linear)
JCUT_LAG = 0.5               # J/L-cut offset in seconds
OFFWHITE_ASS = "&H00D8D8D8"  # unspoken paragraph-karaoke word color
HIGHLIGHT_COLOR = "&H0032E6FF"  # E10 keyword emphasis (ASS BGR: punchy amber)


def temp_path(pattern):
    """Unique temp file path inside BASE_DIR (no collisions between concurrent runs)."""
    return os.path.join(BASE_DIR, pattern.replace("*", uuid4().hex[:10]))


# ============ 1B. PROJECT SYSTEM (create / open / validate / state) ============
class Project:
    """One self-contained folder: source clips, assets, brief, caches, renders.

    Portable by design — every method returns a path derived from `root`, so a
    project folder can be copied or moved and still work. `root` is the only
    absolute path and is never written into project.json."""

    def __init__(self, root, name=None):
        self.root = os.path.abspath(root)
        self.name = name or os.path.basename(self.root)

    # ---- paths ----
    @property
    def clips_dir(self):    return os.path.join(self.root, P_CLIPS)

    @property
    def assets_dir(self):   return os.path.join(self.root, P_ASSETS)

    @property
    def brief_dir(self):    return os.path.join(self.root, P_BRIEF)

    @property
    def analysis_dir(self): return os.path.join(self.root, P_ANALYSIS)

    @property
    def renders_dir(self):  return os.path.join(self.root, P_RENDERS)

    @property
    def state_path(self):   return os.path.join(self.root, P_STATE)

    def analysis(self, *parts):
        """Cache path inside analysis/ (created on demand)."""
        p = os.path.join(self.analysis_dir, *parts)
        os.makedirs(p, exist_ok=True)
        return p

    def new_render_dir(self, base="render"):
        """Append-only render tags: render, render-2, render-3 …
        Never overwrites a previous render."""
        os.makedirs(self.renders_dir, exist_ok=True)
        existing = {d for d in os.listdir(self.renders_dir)
                    if os.path.isdir(os.path.join(self.renders_dir, d))}
        if base not in existing:
            tag = base
        else:
            n = 2
            while f"{base}-{n}" in existing:
                n += 1
            tag = f"{base}-{n}"
        p = os.path.join(self.renders_dir, tag)
        os.makedirs(p, exist_ok=True)
        return p, tag

    # ---- contents ----
    def clips(self):
        """Source videos in clips/ (sorted, hidden files ignored)."""
        if not os.path.isdir(self.clips_dir):
            return []
        return sorted(f for f in os.listdir(self.clips_dir)
                      if f.lower().endswith(SUPPORTED_EXTS) and not f.startswith("."))

    def asset_files(self):
        if not os.path.isdir(self.assets_dir):
            return []
        return sorted(f for f in os.listdir(self.assets_dir)
                      if f.lower().endswith(ASSET_EXTS) and not f.startswith("."))

    def briefs(self):
        """PDFs + plain notes in brief/."""
        if not os.path.isdir(self.brief_dir):
            return []
        return sorted(f for f in os.listdir(self.brief_dir)
                      if f.lower().endswith((".pdf", ".txt", ".md")) and not f.startswith("."))

    def renders(self):
        if not os.path.isdir(self.renders_dir):
            return []
        return sorted(d for d in os.listdir(self.renders_dir)
                      if os.path.isdir(os.path.join(self.renders_dir, d)))

    # ---- state ----
    def _quarantine_state(self, reason):
        """Preserve a corrupt project.json as project.json.corrupt."""
        corrupt = self.state_path + ".corrupt"
        print(f"Warning: Project state {self.state_path} is {reason}; "
              f"preserving it as {corrupt} and continuing with empty state.")
        try:
            os.replace(self.state_path, corrupt)
        except OSError as e:
            print(f"Warning: Could not preserve corrupt project state ({e}).")

    def load_state(self):
        try:
            with open(self.state_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            return {}
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            self._quarantine_state(f"corrupt JSON ({e})")
            return {}
        except OSError as e:
            print(f"Warning: Could not read project state ({e}).")
            return {}
        if not isinstance(data, dict):
            self._quarantine_state("not a JSON object")
            return {}
        return data

    def save_state(self, state):
        """MERGE the given keys into the saved state — never replace it.

        Callers save partial updates (e.g. ask_ingest_trim() saves only
        {"ingest_full": True}). Replacing the file with that payload silently
        erased last_mode, last_render and last_design, so every "remember this
        answer" call destroyed the rest of the project's memory.

        A key explicitly set to None is removed rather than written, so a caller
        can still clear a field. "updated" is refreshed on every save unless the
        caller supplied its own timestamp. Writes are atomic (temp file + fsync
        + os.replace) so a crash never leaves a truncated project.json."""
        tmp_path = self.state_path + ".tmp"
        try:
            if not isinstance(state, dict):
                state = {}
            payload = self.load_state()
            for k, v in state.items():
                if v is None:
                    payload.pop(k, None)
                else:
                    payload[k] = v
            payload.pop("root", None)          # never serialise absolute paths
            payload["name"] = self.name
            payload["updated"] = (state.get("updated")
                                  or time.strftime("%Y-%m-%d %H:%M:%S"))
            try:
                with open(tmp_path, "w", encoding="utf-8") as f:
                    json.dump(payload, f, indent=2, ensure_ascii=False)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp_path, self.state_path)
            except Exception:
                try:
                    if os.path.exists(tmp_path):
                        os.remove(tmp_path)
                except OSError:
                    pass
                raise
            return True
        except OSError as e:
            print(f"⚠️ Could not save project state ({e}).")
            return False

    def summary(self):
        clips = self.clips()
        total = sum((get_video_duration(os.path.join(self.clips_dir, c)) or 0)
                    for c in clips)
        return {"clips": len(clips), "clip_seconds": total,
                "assets": len(self.asset_files()), "briefs": len(self.briefs()),
                "renders": len(self.renders())}


def ensure_project_dirs(project):
    """Create the standard sub-folders for a project (idempotent)."""
    for d in (project.clips_dir, project.assets_dir, project.brief_dir,
              project.analysis_dir, project.renders_dir):
        os.makedirs(d, exist_ok=True)
    return project


def create_project(name):
    """Create a new project folder; returns the Project.

    Any existing folder forces a -2, -3 ... suffix so --new always creates a
    genuinely new project instead of silently reusing an existing one."""
    safe = safe_name(name, 60) or "project"
    root = os.path.join(PROJECTS_DIR, safe)
    n = 2
    while os.path.exists(root):
        root = os.path.join(PROJECTS_DIR, f"{safe}-{n}")
        n += 1
    proj = Project(root)
    ensure_project_dirs(proj)
    if not os.path.exists(proj.state_path):
        proj.save_state({"schema": 1, "created": time.strftime("%Y-%m-%d %H:%M:%S"),
                         "name": proj.name})
    print(f"✅ Created project: {proj.name}\n   {proj.root}")
    return proj


def list_projects():
    """All project folders under projects/ that contain a project.json or clips."""
    if not os.path.isdir(PROJECTS_DIR):
        return []
    out = []
    for d in sorted(os.listdir(PROJECTS_DIR)):
        full = os.path.join(PROJECTS_DIR, d)
        if not os.path.isdir(full):
            continue
        if os.path.isfile(os.path.join(full, P_STATE)) or os.path.isdir(
                os.path.join(full, P_CLIPS)):
            out.append(Project(full, d))
    return out


def project_checklist(project):
    """Validate a project before rendering. Returns (ok, warnings)."""
    ok, warns = True, []
    if not os.path.isdir(project.root):
        return False, [f"project folder is missing: {project.root}"]
    if not project.clips():
        ok = False
        warns.append(f"no source video in {P_CLIPS}/ — drop an .mp4 in "
                     f"{project.clips_dir}")
    for c in project.clips():
        if get_video_duration(os.path.join(project.clips_dir, c)) is None:
            ok = False
            warns.append(f"'{c}' is not readable by ffprobe")
    if not project.asset_files() and os.path.isdir(project.assets_dir):
        warns.append(f"no overlay assets in {P_ASSETS}/ (that's fine, just no b-roll)")
    if not project.briefs():
        warns.append(f"no PDF/notes in {P_BRIEF}/ (campaign blueprint will use web search only)")
    return ok, warns


def print_project_dashboard(project):
    s = project.summary()
    mins, secs = divmod(int(s["clip_seconds"]), 60)
    print("\n" + "=" * 60)
    print(f"📁 PROJECT: {project.name}")
    print(f"   {project.root}")
    print("-" * 60)
    print(f"   Clips   : {s['clips']} file(s) · {mins}m {secs:02d}s total")
    print(f"   Assets  : {s['assets']} overlay asset(s)")
    print(f"   Brief   : {s['briefs']} document(s)")
    print(f"   Renders : {s['renders']} previous")
    print("=" * 60)


def select_project():
    """Project chooser: pick an existing project, create one, or open a folder."""
    os.makedirs(PROJECTS_DIR, exist_ok=True)
    while True:
        projects = list_projects()
        print("\n" + "=" * 60)
        print(f"📂 PROJECTS: {PROJECTS_DIR}")
        if projects:
            for i, p in enumerate(projects, 1):
                s = p.summary()
                print(f"  [{i}] {p.name}  ({s['clips']} clip(s), {s['renders']} render(s))")
        else:
            print("  (no projects yet)")
        print("-" * 60)
        print("  [n] Create a NEW project")
        print("  [p] Open a project folder from anywhere")
        print("=" * 60)
        choice = input("Select a project number, [n]ew, [p]ath, or Enter to refresh: ").strip()

        if not choice:
            continue
        if choice.lower() == "n":
            name = input("  New project name: ").strip()
            if not name:
                print("  ⚠️ A project needs a name.")
                continue
            return ensure_project_dirs(create_project(name))
        if choice.lower() == "p":
            raw = input("  Project folder path: ").strip()
            path = clean_user_path(raw)
            if os.path.isdir(path):
                proj = Project(path)
                created = not project_checklist(proj)[0]
                ensure_project_dirs(proj)
                if created and not os.path.exists(proj.state_path):
                    proj.save_state({"schema": 1, "adopted": True})
                return proj
            print(f"  ❌ Not a folder: {path}")
            continue
        if choice.isdigit() and projects:
            idx = int(choice) - 1
            if 0 <= idx < len(projects):
                return ensure_project_dirs(projects[idx])
        print("❌ Invalid selection.")


def safe_name(text, max_len):
    return "".join(c if c.isalnum() else "_" for c in text)[:max_len].strip("_")


# ================= 2. SHARED CORE: SETUP, CHECKS, PATH SANITIZER =================
def ensure_directories():
    """Create the global roots and shared data folders. Per-project folders are
    made by ensure_project_dirs() when a project is opened."""
    os.makedirs(PROJECTS_DIR, exist_ok=True)
    os.makedirs(PRESETS_DIR, exist_ok=True)
    for sub in ("luts", "music", "sfx", "meme", "voices", "broll", "models"):
        os.makedirs(os.path.join(DATA_DIR, sub), exist_ok=True)


def check_dependencies():
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            print(f"❌ Error: '{tool}' is not installed or not in PATH.")
            print("👉 Run: sudo apt update && sudo apt install -y ffmpeg")
            sys.exit(1)
    if not shutil.which("edge-tts"):
        print("⚠️ Warning: 'edge-tts' not found in PATH. Install via 'pip install edge-tts' "
              "(needed for AI voiceover; offline pyttsx3 fallback will be used).")
    try:
        import pyttsx3  # noqa: F401
    except ImportError:
        print("⚠️ Info: 'pyttsx3' not installed (offline TTS fallback unavailable).")


def require_api_key():
    if not API_KEY:
        print("❌ NANOGPT_API_KEY is not set.")
        print("👉 Linux/macOS: export NANOGPT_API_KEY=\"sk-nano-...\"")
        print("👉 Windows (persistent): setx NANOGPT_API_KEY \"sk-nano-...\"")
        sys.exit(1)


def clean_user_path(raw_input):
    """Handles drag-and-drop quotes, file:// URIs, and backslash-escaped spaces."""
    cleaned = raw_input.strip()
    if (cleaned.startswith("'") and cleaned.endswith("'")) or (
        cleaned.startswith('"') and cleaned.endswith('"')
    ):
        cleaned = cleaned[1:-1].strip()
    if cleaned.startswith("file://"):
        cleaned = urllib.parse.unquote(cleaned[7:])
    if "\\ " in cleaned and not os.path.exists(cleaned):
        unescaped = cleaned.replace("\\ ", " ")
        if os.path.exists(unescaped):
            cleaned = unescaped
    return os.path.expanduser(cleaned)

# ================= 3. SHARED CORE: NANO-GPT API =================
def nano_gpt_chat(messages, model, temperature=0.5, timeout=90, max_retries=3, max_tokens=None):
    """Robust chat call (text OR vision content lists): status checking, retries
    with backoff, reasoning-tag + markdown-fence stripping."""
    payload = {"model": model, "messages": messages, "temperature": temperature}
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens
    if VERBOSE:
        print(f"    [LLM -> {model}] {json.dumps(messages)[:500]}")
    last_err = None
    for attempt in range(max_retries):
        try:
            res = requests.post(API_URL_CHAT, headers=HEADERS, json=payload, timeout=timeout)
            if res.status_code == 200:
                try:
                    body = res.json()
                    if not isinstance(body, dict):
                        raise ValueError("response body is not a JSON object")
                    choices = body.get("choices")
                    if not isinstance(choices, list) or not choices:
                        raise ValueError("response has no choices")
                    choice = choices[0]
                    message = choice.get("message") if isinstance(choice, dict) else None
                    content = message.get("content") if isinstance(message, dict) else None
                    if not isinstance(content, str) or not content.strip():
                        raise ValueError("response has no message content")
                except (ValueError, TypeError, KeyError, IndexError, AttributeError) as e:
                    last_err = f"malformed response: {e}"
                    wait = 2 * (attempt + 1)
                    print(f"    ⚠️ Nano-GPT {last_err}. Retrying in {wait}s...")
                    time.sleep(wait)
                    continue
                content = content.strip()
                if _REASONING_END in content:
                    content = content.split(_REASONING_END)[-1].strip()
                if VERBOSE:
                    print(f"    [LLM <-] {content[:500]}")
                return content
            if res.status_code in (429, 500, 502, 503, 504):
                last_err = f"HTTP {res.status_code}: {res.text[:200]}"
                wait = 2 * (attempt + 1)
                print(f"    ⚠️ Nano-GPT transient error ({last_err}). Retrying in {wait}s...")
                time.sleep(wait)
                continue
            raise RuntimeError(f"Nano-GPT API error {res.status_code}: {res.text[:300]}")
        except requests.RequestException as e:
            last_err = str(e)
            print(f"    ⚠️ Network error talking to Nano-GPT: {e} "
                  f"(attempt {attempt + 1}/{max_retries})")
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"Nano-GPT failed after {max_retries} attempts: {last_err}")


def extract_json(text, kind="object"):
    """Direct parse first, then reasoning-tag + markdown-fence strip + brace/bracket splice.

    `kind` is enforced: "object" only returns a dict, "array" only a list, any
    other value accepts either. Returns None when nothing matching is found."""
    if not text:
        return None
    cleaned = str(text).strip()
    if _REASONING_END in cleaned:
        cleaned = cleaned.split(_REASONING_END)[-1].strip()

    def _matches(val):
        if kind == "object":
            return isinstance(val, dict)
        if kind == "array":
            return isinstance(val, list)
        return isinstance(val, (dict, list))

    # Markdown fences: case-insensitive info string (```json, ```JSON, bare ```).
    # Prefer the last complete fenced block; tolerate an unclosed opening fence.
    blocks = [b.strip() for b in re.findall(
        r"```[^\s`]*[ \t]*\r?\n?(.*?)```", cleaned, flags=re.DOTALL) if b.strip()]
    if blocks:
        cleaned = blocks[-1]
    else:
        last_open = None
        for m in re.finditer(r"```[^\s`]*[ \t]*\r?\n?", cleaned):
            last_open = m
        if last_open is not None:
            cleaned = cleaned[last_open.end():].strip()

    if not cleaned:
        return None
    try:
        parsed = json.loads(cleaned)
        return parsed if _matches(parsed) else None
    except (json.JSONDecodeError, TypeError, ValueError):
        pass

    if kind == "object":
        pairs = [(cleaned.find("{"), cleaned.rfind("}"))]
    elif kind == "array":
        pairs = [(cleaned.find("["), cleaned.rfind("]"))]
    else:
        pairs = [(cleaned.find("{"), cleaned.rfind("}")),
                 (cleaned.find("["), cleaned.rfind("]"))]
    for s, e in pairs:
        if s != -1 and e > s:
            try:
                parsed = json.loads(cleaned[s:e + 1])
            except (json.JSONDecodeError, TypeError, ValueError):
                continue
            if _matches(parsed):
                return parsed
    return None


# ---- Rule 4: one contract every planner prompt ends with -------------------
# The program ingests exact numbers, so every AI reply is described the same
# way: raw JSON, exact keys, unquoted numbers, no prose. Prompts that used to
# say only "Return ONLY raw JSON" now append this, so the model is never left
# guessing about types.
JSON_CONTRACT = (
    "\nOUTPUT CONTRACT (the program parses this literally):\n"
    "- Reply with ONE raw JSON object and nothing else. No prose, no markdown "
    "fences, no comments, no trailing text.\n"
    "- Use EXACTLY the keys shown above. Do not add, rename, or omit keys.\n"
    "- All times are NUMBERS in seconds, unquoted (3.5, not \"3.5\").\n"
    "- All fractions/volumes are NUMBERS in 0.0-1.0, unquoted.\n"
    "- If you cannot answer, return the empty form shown (e.g. {\"sfx\": []})."
)


def as_float(value, default=None, lo=None, hi=None):
    """Coerce a model-supplied value to a bounded float, or return default.

    Rule 4: the renderer must never receive a string, a null, or an
    out-of-range number just because the model formatted its reply loosely."""
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    if out != out:                      # NaN
        return default
    if lo is not None:
        out = max(lo, out)
    if hi is not None:
        out = min(hi, out)
    return out


def get_subscription_text_model(strategy="flash"):
    try:
        res = requests.get(API_URL_MODELS, headers=HEADERS, timeout=15)
        if res.status_code == 200:
            models = [m["id"] for m in res.json().get("data", []) if "id" in m]
            if strategy == "reasoning":
                for preferred in ("r1", "reasoning", "thinking", "pro"):
                    for m in models:
                        if preferred in m.lower():
                            return m
                return DEFAULT_TEXT_MODEL
            if DEFAULT_TEXT_MODEL in models:
                return DEFAULT_TEXT_MODEL
            for preferred in ("flash", "deepseek", "qwen", "gemma"):
                for m in models:
                    if preferred in m.lower() and "thinking" not in m.lower() and "r1" not in m.lower():
                        return m
            if models:
                return models[0]
    except requests.RequestException as e:
        print(f"⚠️ Could not fetch model list ({e}); using default model.")
    return DEFAULT_TEXT_MODEL

# ================= 4. SHARED CORE: FFMPEG HELPERS =================
def _is_ffmpeg_binary(prog):
    """True only for the real ffmpeg executable — run_ffmpeg() is ALSO used to
    launch edge-tts, which would choke on ffmpeg-only flags."""
    base = os.path.basename(str(prog)).lower()
    return base in ("ffmpeg", "ffmpeg.exe")


def _ffmpeg_prefix(with_progress):
    """Global ffmpeg flags prepended to every invocation.
    -nostdin is the important one: without it ffmpeg (and the concat/lavfi
    demuxers) can steal bytes from this program's interactive stdin, which
    silently corrupts the NEXT input() prompt during long renders."""
    pre = ["-hide_banner", "-nostdin", "-loglevel", "info" if VERBOSE else "error"]
    if with_progress:
        pre += ["-progress", "pipe:2", "-nostats"]
    return pre


def run_ffmpeg(cmd, cwd=None, label="ffmpeg", timeout=None, total_duration=None):
    """Checked subprocess run; prints stderr tail on failure.

    Hardened vs. the original:
      * ffmpeg gets -nostdin (never eats the interactive prompt's stdin),
        -hide_banner and a quiet -loglevel (VERBOSE restores the full chat).
      * optional `total_duration` → live percentage progress + ETA line.
      * optional `timeout` → a hung encode is reported instead of freezing.
    Non-ffmpeg commands (edge-tts) are launched exactly as before."""
    cmd = list(cmd)
    if VERBOSE:
        print(f"    [cmd] {' '.join(str(c) for c in cmd)}")

    if not _is_ffmpeg_binary(cmd[0]):
        return _run_ffmpeg_plain(cmd, cwd, label, timeout)

    want_progress = bool(total_duration and total_duration > 0.5 and not VERBOSE)
    flags = [str(a) for a in cmd]
    if "-nostdin" not in flags:
        cmd = [cmd[0]] + _ffmpeg_prefix(want_progress) + cmd[1:]
    elif want_progress and "-progress" not in flags:
        cmd = [cmd[0]] + ["-progress", "pipe:2", "-nostats"] + cmd[1:]

    if want_progress:
        return _run_ffmpeg_with_progress(cmd, cwd, label, float(total_duration),
                                         timeout=timeout)
    return _run_ffmpeg_plain(cmd, cwd, label, timeout)


def _run_ffmpeg_plain(cmd, cwd, label, timeout):
    try:
        res = subprocess.run(cmd, cwd=cwd, stdout=subprocess.DEVNULL,
                             stderr=subprocess.PIPE, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        print(f"❌ {label} timed out after {timeout}s (process killed).")
        return False
    except OSError as e:
        print(f"❌ Could not execute {label}: {e}")
        return False
    if res.returncode != 0:
        if res.returncode in (-9, 137):
            print(f"❌ {label} was killed by the system (out of memory). "
                  f"The filtergraph needed more RAM than this machine has free.")
            print("   Tip: close other apps, then re-run — finished clips are kept.")
            return False
        tail = (res.stderr or "(no stderr)")[-500:]
        print(f"❌ {label} failed:\n{tail}")
        return False
    return True


def _run_ffmpeg_with_progress(cmd, cwd, label, total_duration, timeout=None):
    """Streams ffmpeg's -progress key/value output into a single-line % + ETA bar.
    Any streaming failure still ends in a correct success/failure verdict."""
    try:
        proc = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                text=True, bufsize=1, errors="replace")
    except OSError as e:
        print(f"❌ Could not execute {label}: {e}")
        return False

    timed_out = [False]
    timer = None

    def _kill_on_timeout():
        if proc.poll() is None:
            timed_out[0] = True
            try:
                proc.kill()
            except OSError:
                pass

    if timeout is not None:
        timer = threading.Timer(timeout, _kill_on_timeout)
        timer.daemon = True
        timer.start()

    err_tail, last_pct, started = [], -1, time.time()
    try:
        for line in proc.stderr:
            err_tail.append(line)
            if len(err_tail) > 80:
                del err_tail[:-80]
            if not line.startswith("out_time_us="):
                continue
            try:
                done_s = int(line.split("=", 1)[1].strip()) / 1_000_000.0
            except (ValueError, IndexError):
                continue
            pct = int(min(100.0, max(0.0, done_s / total_duration * 100)))
            if pct == last_pct:
                continue
            last_pct = pct
            elapsed = time.time() - started
            eta = (elapsed / (pct / 100.0) - elapsed) if pct >= 2 else 0.0
            print(f"\r    ⏳ {label}: {pct:3d}%  (eta {_fmt_eta(eta)})   ",
                  end="", flush=True)
        proc.wait()
    except KeyboardInterrupt:
        if timer is not None:
            timer.cancel()
        proc.kill()
        try:
            proc.wait(timeout=5)
        except Exception:
            pass
        print(f"\n    ⛔ {label} interrupted by user.")
        raise
    finally:
        if timer is not None:
            timer.cancel()
        if proc.stderr is not None:
            try:
                proc.stderr.close()
            except OSError:
                pass
        if last_pct >= 0:
            print()
    if timed_out[0]:
        print(f"❌ {label} timed out after {timeout}s (process killed).")
        return False
    if proc.returncode != 0:
        # A SIGKILL almost always means the kernel OOM killer took ffmpeg down,
        # exactly as it did on these clips. Reporting that plainly beats dumping
        # the last chunk of -progress output, which is what confused the user:
        # the "error" shown was ordinary progress lines, not an ffmpeg error.
        if proc.returncode in (-9, 137):
            print(f"❌ {label} was killed by the system (out of memory). "
                  f"The filtergraph needed more RAM than this machine has free.")
            print("   Tip: close other apps, then re-run — finished clips are kept.")
            return False
        # Ignore -progress key/value chatter when choosing what to show.
        noise = ("out_time", "frame=", "fps=", "bitrate=", "total_size=",
                 "dup_frames=", "drop_frames=", "speed=", "progress=",
                 "stream_0_", "out_time_us", "out_time_ms")
        real = [ln for ln in err_tail
                if not any(n in ln for n in noise) and ln.strip()]
        tail = "".join(real[-12:]).strip() or "".join(err_tail).strip() or "(no stderr)"
        print(f"❌ {label} failed:\n{tail[-900:]}")
        return False
    return True


# ---- Hardware encoder detection (opt-in; always falls back to libx264) ----
_HW_ENCODER_CACHE = {}


# ---- GPU capability probe (one question, asked once, remembered) ------------
_GPU_PROBE_CACHE = {}


# ---- B-roll / overlay library + optional planning context -------------------
VISUAL_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".mp4", ".mov", ".webm")


def list_broll_library(project_root=None):
    """Every visual asset usable as B-roll/overlay.

    Per-project <assets>/* wins over the global data/broll/*, so a project can
    override a shared cutaway by using the same filename. Returns
    [(path, filename, source)] where source is 'project' or 'global'."""
    seen, out = set(), []
    roots = []
    if project_root:
        roots.append((_project_assets_dir(project_root), "project"))
    roots.append((os.path.join(DATA_DIR, "broll"), "global"))
    for root, source in roots:
        if not os.path.isdir(root):
            continue
        for name in sorted(os.listdir(root)):
            if name.startswith(".") or not name.lower().endswith(VISUAL_EXTS):
                continue
            # Sub-folders (e.g. assets/sfx) are audio libraries, not visuals.
            full = os.path.join(root, name)
            if not os.path.isfile(full):
                continue
            key = name.lower()
            if key in seen:
                continue
            seen.add(key)
            out.append((full, name, source))
    return out


def collect_brief_text(project_root, limit=12000):
    """Optional brief material: .txt/.md files in brief/ plus a cached blueprint.

    Returns '' when there is nothing — never an error, never a network call."""
    chunks = []
    brief_dir = os.path.join(project_root, P_BRIEF)
    if os.path.isdir(brief_dir):
        for name in sorted(os.listdir(brief_dir)):
            if not name.lower().endswith((".txt", ".md", ".markdown")):
                continue
            try:
                with open(os.path.join(brief_dir, name), "r", encoding="utf-8",
                          errors="replace") as f:
                    text = f.read().strip()
                if text:
                    chunks.append(f"--- {name} ---\n{text}")
            except OSError:
                continue
    blueprint = os.path.join(project_root, P_ANALYSIS, "blueprint.txt")
    if os.path.isfile(blueprint):
        try:
            with open(blueprint, "r", encoding="utf-8", errors="replace") as f:
                text = f.read().strip()
            if text:
                chunks.append(f"--- blueprint.txt ---\n{text}")
        except OSError:
            pass
    joined = "\n\n".join(chunks)
    return joined[:limit]


def build_broll_context(project_root, transcript_text, design, ai_settings=None):
    """Assemble whatever placement context actually exists.

    Every source is independent and optional: transcript (always), brief text
    (.txt/.md/blueprint), the user's natural-language instruction, and — only
    when the caller already extracted them — the vision screenshots. Nothing
    here triggers a network call or a PDF parse, so a project with none of these
    still renders.

    Returns (context_text, sources_used) where sources_used is a list of short
    labels for the progress output."""
    parts, used = [], []
    if transcript_text:
        parts.append(f"TRANSCRIPT (what is being said):\n{transcript_text[:8000]}")
        used.append("transcript")

    brief = collect_brief_text(project_root)
    if brief:
        parts.append(f"PROJECT BRIEF / NOTES:\n{brief}")
        used.append("brief")

    nl = (design.get("nl_instructions") or "").strip()
    if nl:
        parts.append(f"USER'S OWN INSTRUCTION (obey this over your own judgement):\n{nl}")
        used.append("your instruction")

    vision_lines = design.get("_vision_context") or ""
    if vision_lines:
        parts.append(f"WHAT IS ON SCREEN (timestamped):\n{vision_lines}")
        used.append("vision screenshots")

    return "\n\n".join(parts), used


def probe_gpu_capabilities():
    """What acceleration is ACTUALLY usable on this machine.

    Every answer comes from a real test, never from a version string:
      * encoder  — detect_hw_encoder() encodes a throwaway frame.
      * opencv   — cv2.cuda reports a device count.
      * whisper  — shares the CUDA availability of the OpenCV/torch stack; we
                   only claim it when a CUDA device is genuinely present.
    Cached, so the whole probe costs one pass per process."""
    if _GPU_PROBE_CACHE:
        return _GPU_PROBE_CACHE

    encoder = detect_hw_encoder("auto")
    cuda_count = 0
    try:
        cv2 = _load_cv2()
        if cv2 is not None and hasattr(cv2, "cuda"):
            cuda_count = int(cv2.cuda.getCudaEnabledDeviceCount())
    except Exception:      # noqa: BLE001 - a broken cv2 must never block startup
        cuda_count = 0

    info = {
        "encoder": encoder["name"] if encoder else None,
        "cuda_devices": cuda_count,
        "has_gpu": bool(encoder) or cuda_count > 0,
    }
    info["summary"] = (
        f"GPU: {info['encoder']} + {cuda_count} CUDA device(s)"
        if info["has_gpu"] else "GPU: none detected — CPU only")
    _GPU_PROBE_CACHE.update(info)
    return _GPU_PROBE_CACHE


def quiet_opencv_logs():
    """Silence OpenCV 5's benign DNN warning.

    OpenCV 5.0's new graph engine prints
      "setPreferableTarget Targets are not supported by the new graph engine"
    on every FaceDetectorYN use. It is NOT an error: detect() still returns
    results. OPENCV_LOG_LEVEL is read when cv2 is first imported, so this must
    run BEFORE `import cv2` to have any effect (verified empirically)."""
    os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")


# ---- Sound library: global data/ folder + per-project overrides -------------
AUDIO_LIB_KINDS = ("sfx", "meme", "music", "voices")
AUDIO_EXTS = (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".opus")


def library_dir(kind):
    """Global library folder for one audio kind, e.g. data/sfx."""
    return os.path.join(DATA_DIR, kind)


def project_library_dir(project_root, kind):
    """Per-project override folder, e.g. <project>/assets/sfx."""
    return os.path.join(_project_assets_dir(project_root), kind)


def list_library(kind, project_root=None, include_project=True):
    """Every audio file usable for `kind`.

    Global data/<kind>/ comes first, then the project's assets/<kind>/. A project
    file with the same basename SHADOWS the global one, so a project can replace
    a shared sound without editing the library. Returns [(path, label), ...]
    where label is what the picker and the AI see."""
    seen, out = set(), []
    roots = []
    if project_root and include_project:
        roots.append(project_library_dir(project_root, kind))
    roots.append(library_dir(kind))
    for root in roots:
        if not os.path.isdir(root):
            continue
        for name in sorted(os.listdir(root)):
            if name.startswith(".") or not name.lower().endswith(AUDIO_EXTS):
                continue
            key = os.path.splitext(name)[0].lower()
            if key in seen:
                continue          # project override wins
            seen.add(key)
            out.append((os.path.join(root, name), name))
    return out


def detect_hw_encoder(prefer="cpu"):
    """Probe for a WORKING H.264 hardware encoder. Cached per preference.
    SAFETY: each candidate is verified by really encoding one test frame, so an
    ffmpeg build that merely *lists* nvenc/qsv without a usable GPU is rejected
    here and the render silently stays on libx264 (never a failed render)."""
    key = str(prefer or "cpu").lower()
    if key in ("none", "off", "cpu", "libx264", "software", ""):
        return None
    if key in _HW_ENCODER_CACHE:
        return _HW_ENCODER_CACHE[key]

    candidates = {
        "nvenc": {"name": "h264_nvenc",
                  "args": ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr",
                           "-cq", "20", "-b:v", "0", "-pix_fmt", "yuv420p"]},
        "qsv": {"name": "h264_qsv",
                "args": ["-c:v", "h264_qsv", "-global_quality", "22",
                         "-pix_fmt", "nv12"]},
    }
    order = ["nvenc", "qsv"] if key in ("auto", "any", "hw") else [key]
    found = None
    for cand in order:
        spec = candidates.get(cand)
        if not spec:
            continue
        try:
            test = subprocess.run(
                ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-y",
                 "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.1",
                 "-frames:v", "1"] + spec["args"] + ["-f", "null", "-"],
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=25)
            if test.returncode == 0:
                found = spec
                break
        except (OSError, subprocess.SubprocessError):
            continue
    _HW_ENCODER_CACHE[key] = found
    return found


def video_encode_args(design, crf=20, preset="fast"):
    """Video codec args for a render. Returns software libx264 args UNLESS the
    user opted into hardware encoding AND a working encoder was verified.
    Default (missing/'cpu'/'libx264') is byte-identical to the original program."""
    want = design.get("hw_encoder", "cpu") if isinstance(design, dict) else "cpu"
    hw = detect_hw_encoder(want)
    if hw:
        return list(hw["args"])
    return ["-c:v", "libx264", "-preset", preset, "-crf", str(crf),
            "-pix_fmt", "yuv420p"]


def probe_dimensions(video_path):
    """Return (width, height) of the first video stream, or (0, 0)."""
    cmd = ["ffprobe", "-v", "error", "-select_streams", "v:0",
           "-show_entries", "stream=width,height", "-of", "csv=p=0", video_path]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        w, h = (res.stdout or "").strip().split(",")[:2]
        return int(w), int(h)
    except (subprocess.SubprocessError, OSError, ValueError):
        return 0, 0


def get_video_duration(video_path):
    cmd = ["ffprobe", "-v", "error", "-show_entries", "format=duration",
           "-of", "default=noprint_wrappers=1:nokey=1", video_path]
    try:
        return float(subprocess.check_output(cmd).decode("utf-8").strip())
    except (subprocess.CalledProcessError, ValueError, OSError):
        print(f"⚠️ Warning: ffprobe could not read duration of '{os.path.basename(video_path)}'.")
        return None


def get_video_resolution(video_path):
    """(w, h) of the first video stream, or (None, None).

    FIX: the original split the ffprobe output on 'x', but with
    `-of default=noprint_wrappers=1:nokey=1` ffprobe prints width and height on
    SEPARATE lines ("640\\n360"), so the split always raised ValueError and this
    function always returned (None, None). That silently disabled the entire
    sub-1080p sharpening gate. Parse the two values robustly instead — both the
    newline form and an 'x'-joined form are accepted."""
    cmd = ["ffprobe", "-v", "error", "-select_streams", "v:0",
           "-show_entries", "stream=width,height",
           "-of", "default=noprint_wrappers=1:nokey=1", video_path]
    try:
        out = subprocess.check_output(cmd).decode("utf-8", "replace").strip()
    except (subprocess.CalledProcessError, OSError):
        return None, None
    nums = [p for p in out.replace("x", "\n").replace(",", "\n").split() if p.strip()]
    if len(nums) >= 2:
        try:
            w, h = int(float(nums[0])), int(float(nums[1]))
            if w > 0 and h > 0:
                return w, h
        except ValueError:
            pass
    return None, None


def get_video_fps(video_path):
    cmd = ["ffprobe", "-v", "error", "-select_streams", "v:0",
           "-show_entries", "stream=r_frame_rate",
           "-of", "default=noprint_wrappers=1:nokey=1", video_path]
    try:
        num, den = subprocess.check_output(cmd).decode("utf-8").strip().split("/")
        f = float(num) / float(den)
        return min(max(f, 5.0), 120.0)
    except (subprocess.CalledProcessError, ValueError, ZeroDivisionError, OSError):
        return 30.0


def parse_timecode(s):
    """'00:10:00' / '10:30' / '630' → seconds (float), or None if invalid."""
    s = str(s).strip()
    if not s:
        return None
    parts = s.split(":")
    try:
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
        if len(parts) == 2:
            return int(parts[0]) * 60 + float(parts[1])
        return float(s)
    except ValueError:
        return None


def audio_edit_offset(design):
    """Caption-time shift (seconds) for L-Cuts so captions stay married to the voice."""
    return JCUT_LAG if design.get("audio_edit") == "lcut" else 0.0


def audio_edit_pad(design):
    """Extra render length (seconds) added by J/L-Cut treatments."""
    return JCUT_LAG if design.get("audio_edit") in ("jcut", "lcut") else 0.0


def extract_audio(vid_input_args, audio_path, limit=None):
    print("\n[•] 🎬 Extracting 16kHz mono audio via FFmpeg...")
    cmd = (["ffmpeg", "-y"] + vid_input_args +
           (["-t", f"{limit:.2f}"] if limit else []) +
           ["-vn", "-acodec", "pcm_s16le", "-ar", "16000", "-ac", "1", audio_path])
    ok = run_ffmpeg(cmd, label="audio extraction")
    if not ok or not os.path.exists(audio_path) or os.path.getsize(audio_path) < 1000:
        print("❌ Error: Could not extract audio. Make sure the video has an audible voice track.")
        sys.exit(1)


def get_total_duration(video_names, project_dir):
    """Total runtime (seconds) of a campaign video sequence.

    FIX: this function was CALLED in run_whop_mode() but never defined, so every
    multi-video Whop run crashed with NameError. Sums each clip with ffprobe and
    returns None only when nothing could be measured (callers already handle
    None by falling back to a random/zero B-roll start)."""
    total = 0.0
    measured = 0
    for name in video_names or []:
        d = get_video_duration(os.path.join(project_dir, name))
        if d and d > 0:
            total += d
            measured += 1
    if not measured:
        return None
    return total


def write_concat_file(path, video_paths, repeats=1):
    """Concat demuxer list with single-quote escaping and entry repetition
    (repeats cover TTS duration without -stream_loop on the concat demuxer)."""
    def q(p):
        return p.replace("\\", "/").replace("'", "'\\''")
    with open(path, "w", encoding="utf-8") as f:
        for _ in range(max(1, repeats)):
            for p in video_paths:
                f.write(f"file '{q(p)}'\n")

# ================= 5. SHARED CORE: WHISPER (PyAV BYPASS) =================
_WHISPER_CACHE = {}


def load_whisper(ai_settings):
    """Load (or reuse) a faster-whisper model.
    PERF: a Whop run can call transcribe_audio() up to 3x (voiceover + original
    audio fallback). Reloading a model each time re-reads hundreds of MB from
    disk, so the loaded model is cached per (size, device) for the process.
    Reusing a WhisperModel object across sequential transcribe() calls is safe
    (faster-whisper keeps no cross-call state)."""
    size, device = ai_settings["whisper_size"], ai_settings["device"]
    key = (size, device)
    if key in _WHISPER_CACHE:
        return _WHISPER_CACHE[key]
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        print("Missing required Python package: faster-whisper. "
              "Install with: pip install -r requirements.txt")
        sys.exit(1)
    ctype = "float16" if device == "cuda" else "int8"
    try:
        model = WhisperModel(size, device=device, compute_type=ctype)
    except Exception as e:  # CUDA→CPU fallback
        if device == "cuda":
            print(f"⚠️ Warning: CUDA/GPU failed ({e}). Falling back to CPU...")
            key = (size, "cpu")
            if key in _WHISPER_CACHE:
                return _WHISPER_CACHE[key]
            model = WhisperModel(size, device="cpu", compute_type="int8")
        else:
            print(f"❌ Error loading Whisper model: {e}")
            sys.exit(1)
    _WHISPER_CACHE[key] = model
    return model


def transcribe_audio(audio_path, ai_settings):
    print(f"\n[•] 🧠 Transcribing locally with faster-whisper "
          f"('{ai_settings['whisper_size']}' on {ai_settings['device'].upper()})...")
    model = load_whisper(ai_settings)

    # PyAV bypass: decode WAV with stdlib wave into a float32 numpy array
    with wave.open(audio_path, "rb") as wf:
        frames = wf.readframes(wf.getnframes())
    audio_data = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0

    segments, info = model.transcribe(
        audio_data, word_timestamps=True, vad_filter=True,
        language=ai_settings["language"]
    )

    transcript_lines, words = [], []
    for seg in segments:
        text = seg.text.strip()
        if text:
            transcript_lines.append(f"[{seg.start:.1f}s - {seg.end:.1f}s] {text}")
            print(f"  [{seg.start:6.1f}s -> {seg.end:6.1f}s] {text}")
        for w in (seg.words or []):
            if w.word.strip():
                words.append({"word": w.word.strip(),
                              "start": max(0.0, float(w.start)),
                              "end": max(0.0, float(w.end))})

    if not words:
        print("❌ No spoken words were detected in the audio track.")
        sys.exit(1)

    duration = float(info.duration or 0.0)
    if duration <= 0:
        duration = words[-1]["end"]
    return "\n".join(transcript_lines), words, duration


def slice_words(all_words, st, et, duration):
    """Slice transcript words overlapping [st, et) and retime to clip-local time."""
    return [{"word": w["word"],
             "start": max(0.0, w["start"] - st),
             "end": min(duration, w["end"] - st)}
            for w in all_words if w["end"] > st and w["start"] < et]

# ============ 5B. ANALYSIS: TRANSCRIPT CACHE, PAUSES, SENTENCES ============
def file_signature(path):
    """Cheap fingerprint (size + mtime + name) used to key caches per source."""
    try:
        st = os.stat(path)
        return f"{os.path.basename(path)}:{st.st_size}:{int(st.st_mtime)}"
    except OSError:
        return os.path.basename(str(path))


def _transcript_cache_path(project, video_path, ai_settings, trim):
    """<project>/analysis/transcripts/<name>__<whisper>_<lang>[_<trim>].json"""
    key = safe_name(os.path.splitext(os.path.basename(video_path))[0], 40) or "source"
    win = ""
    if trim and trim.get("trim_end"):
        win = (f"_{float(trim.get('trim_start') or 0.0):.2f}-"
               f"{float(trim['trim_end']):.2f}")
    lang = ai_settings.get("language") or "auto"
    base = f"{key}__{ai_settings.get('whisper_size', 'base')}_{lang}{win}"
    root = project.analysis("transcripts") if project else os.path.join(BASE_DIR, "analysis_tmp")
    return os.path.join(root, base + ".json")


def load_transcript_cache(project, video_path, ai_settings, trim):
    """Return (transcript, words, duration) from cache when it matches this
    exact source + settings, else None. C1: makes re-runs instant."""
    path = _transcript_cache_path(project, video_path, ai_settings, trim)
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return None
    if data.get("signature") != file_signature(video_path):
        return None
    words = data.get("words") or []
    if not words:
        return None
    print(f"  ♻️ Reusing cached transcript ({len(words)} words) — no re-transcribing.")
    return data.get("transcript", ""), words, float(data.get("duration") or 0.0)


def save_transcript_cache(project, video_path, ai_settings, trim,
                          transcript, words, duration):
    path = _transcript_cache_path(project, video_path, ai_settings, trim)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"signature": file_signature(video_path),
                       "whisper_size": ai_settings.get("whisper_size"),
                       "language": ai_settings.get("language"),
                       "duration": duration, "transcript": transcript,
                       "words": words}, f, ensure_ascii=False)
        return path
    except OSError:
        return None


def transcribe_cached(project, video_path, temp_audio, ai_settings, trim,
                      in_args, limit, force=False):
    """Cached transcription. Returns (transcript, words, duration).
    Extracts audio only when the cache misses (C1 + C2)."""
    if not force:
        cached = load_transcript_cache(project, video_path, ai_settings, trim)
        if cached:
            return cached
    extract_audio(in_args, temp_audio, limit=limit)
    transcript, words, duration = transcribe_audio(temp_audio, ai_settings)
    save_transcript_cache(project, video_path, ai_settings, trim,
                          transcript, words, duration)
    return transcript, words, duration


def detect_pauses(media_path, min_silence=0.28, noise_db=-32):
    """A3: one ffmpeg silencedetect pass → [[start,end], ...] internal pauses.
    Never fails the run: returns [] if ffmpeg can't analyse the file."""
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-i", media_path, "-vn",
           "-af", f"silencedetect=noise={noise_db}dB:d={min_silence}",
           "-f", "null", "-"]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    except (subprocess.SubprocessError, OSError):
        return []
    spans, start = [], None
    for line in (res.stderr or "").splitlines():
        if "silence_start:" in line:
            try:
                start = float(line.split("silence_start:")[1].split()[0])
            except (ValueError, IndexError):
                start = None
        elif "silence_end:" in line and start is not None:
            try:
                end = float(line.split("silence_end:")[1].split()[0])
                spans.append([max(0.0, start), max(0.0, end)])
            except (ValueError, IndexError):
                pass
            start = None
    return spans


def detect_scene_changes(media_path, threshold=0.30):
    """D1: find visual transitions so dead-air cutting never slices through a
    dissolve, swipe or zoom the creator put there on purpose.

    Returns sorted absolute timestamps. Never fails the run."""
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-i", media_path,
           "-vf", f"select='gt(scene,{threshold})',metadata=print",
           "-an", "-f", "null", "-"]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    except (subprocess.SubprocessError, OSError):
        return []
    cuts = []
    for line in (res.stderr or "").splitlines():
        if "pts_time:" not in line:
            continue
        try:
            cuts.append(float(line.split("pts_time:")[1].split()[0]))
        except (ValueError, IndexError):
            pass
    return sorted(set(cuts))


# ---- E9: face-driven reframe ----------------------------------------------
def _load_cv2():
    """Import OpenCV lazily so the program still runs without it."""
    # Must be set BEFORE the import: OpenCV reads the level once at load time,
    # which is what makes 5.0's benign DNN "setPreferableTarget" warning
    # disappear instead of printing on every face-tracking pass.
    quiet_opencv_logs()
    try:
        import cv2  # noqa: F401
        return cv2
    except ImportError:
        return None


# NOTE: raw.githubusercontent returns a 131-byte Git-LFS pointer for this file,
# so the media.githubusercontent endpoint (which serves the real binary) is used.
YUNET_URL = ("https://media.githubusercontent.com/media/opencv/opencv_zoo/main/"
             "models/face_detection_yunet/face_detection_yunet_2023mar.onnx")
YUNET_FILE = "face_detection_yunet_2023mar.onnx"
HAAR_URL = ("https://raw.githubusercontent.com/opencv/opencv/4.x/"
            "data/haarcascades/haarcascade_frontalface_default.xml")


def _download_model(url, dest, min_bytes=100000):
    """Fetch a model file once and cache it. Returns dest or None.
    `min_bytes` also rejects Git-LFS pointer files, which are ~130 bytes."""
    if os.path.exists(dest) and os.path.getsize(dest) >= min_bytes:
        return dest
    try:
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        print(f"    ⬇️ Downloading {os.path.basename(dest)} once (cached after this)...")
        import urllib.request
        with urllib.request.urlopen(url, timeout=60) as r:
            blob = r.read()
        if len(blob) < min_bytes:
            return None
        with open(dest, "wb") as f:
            f.write(blob)
        print(f"    ✅ Cached at {dest}")
        return dest
    except (OSError, ValueError) as e:
        print(f"    ⚠️ Could not download {os.path.basename(dest)} ({e}).")
        return None


def _build_face_detector(cv2, frame_w, frame_h):
    """E9: build a face detector, preferring YuNet (OpenCV >= 4.5.5) and falling
    back to the Haar cascade for older OpenCV builds.

    OpenCV 5.0 removed CascadeClassifier entirely, so YuNet is the primary path;
    the Haar branch exists for users on older versions. Returns a callable
    `detect(frame_bgr) -> list[(x, y, w, h)]` or None."""
    models = os.path.join(DATA_DIR, "models")

    # ---- YuNet (preferred: much more accurate than Haar) ----
    if hasattr(cv2, "FaceDetectorYN"):
        path = _download_model(YUNET_URL, os.path.join(models, YUNET_FILE))
        if path:
            try:
                det = cv2.FaceDetectorYN.create(path, "", (320, 320), 0.6, 0.3, 5000)

                def yunet(frame_bgr):
                    h, w = frame_bgr.shape[:2]
                    det.setInputSize((w, h))
                    _rc, faces = det.detect(frame_bgr)
                    out = []
                    if faces is not None:
                        for f in faces:
                            x, y, ww, hh = f[0], f[1], f[2], f[3]
                            out.append((float(x), float(y), float(ww), float(hh)))
                    return out
                return yunet
            except Exception as e:      # noqa: BLE001 - any cv2 error → fall back
                print(f"    ⚠️ YuNet unavailable ({type(e).__name__}) — trying Haar.")

    # ---- Haar fallback (older OpenCV) ----
    if hasattr(cv2, "CascadeClassifier"):
        try:
            path = os.path.join(getattr(cv2.data, "haarcascades", ""),
                                "haarcascade_frontalface_default.xml")
            if not (os.path.exists(path) and os.path.getsize(path) > 10000):
                path = _download_model(HAAR_URL, os.path.join(
                    models, "haarcascade_frontalface_default.xml"), min_bytes=10000)
            if path:
                cascade = cv2.CascadeClassifier(path)
                if not cascade.empty():
                    def haar(frame_bgr):
                        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
                        faces = cascade.detectMultiScale(gray, 1.15, 5, minSize=(28, 28))
                        return [(float(a), float(b), float(c), float(d))
                                for a, b, c, d in faces]
                    return haar
        except Exception:               # noqa: BLE001
            pass
    return None


def detect_face_centres(media_path, sample_fps=2.0, max_samples=None, start=0.0, end=None,
                        multi_face_ok=False):
    """E9: sample the video and return [(t, cx, cy, w, h), ...] face boxes.

    cx/cy are normalised 0..1 centre coordinates (x from LEFT, y from TOP).
    `max_samples` defaults to None (process every sampled frame); an explicit
    integer caps the number of frames examined. `multi_face_ok` (podcast mode)
    keeps every face instead of only the largest, which lets the caller pick a
    stable subject. Returns None if no detector is available, and [] if no face
    is ever found (→ caller keeps a static crop)."""
    cv2 = _load_cv2()
    if cv2 is None:
        print("    ⚠️ OpenCV not installed — face tracking unavailable, "
              "keeping the static crop.")
        return None

    # PERF: ffmpeg decodes the sampled frames an order of magnitude faster than
    # OpenCV's per-frame seeking (19s vs 149s on a 3-min 720p segment), so the
    # frames are pulled by ffmpeg and only the detection runs in OpenCV.
    tmpdir = temp_path("face_*.d")
    detector = None
    results = []
    try:
        os.makedirs(tmpdir, exist_ok=True)
        cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-y"]
        if start > 0:
            cmd += ["-ss", f"{start:.3f}"]
        cmd += ["-i", media_path]
        duration = (end - start) if end is not None else None
        if duration:
            cmd += ["-t", f"{duration:.3f}"]
        cmd += ["-vf", f"fps={sample_fps:g},scale=640:-1", "-q:v", "4",
                os.path.join(tmpdir, "f_%05d.jpg")]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
        except (subprocess.SubprocessError, OSError) as e:
            print(f"    ⚠️ Frame sampling failed ({e}).")
            return None
        if res.returncode != 0:
            return None

        frames = sorted(f for f in os.listdir(tmpdir) if f.startswith("f_"))
        if not frames:
            return []
        for i, fn in enumerate(frames):
            if max_samples is not None and i >= max_samples:
                break
            img = cv2.imread(os.path.join(tmpdir, fn))
            if img is None:
                continue
            if detector is None:
                detector = _build_face_detector(cv2, img.shape[1], img.shape[0])
                if detector is None:
                    print("    ⚠️ No face detector available — keeping the static crop.")
                    return None
            t = start + i / float(sample_fps)
            h, w = img.shape[:2]
            faces = detector(img)
            if faces:
                faces = sorted(faces, key=lambda r: r[2] * r[3], reverse=True)
                use = faces if multi_face_ok else faces[:1]
                for (fx, fy, fw, fh) in use:
                    cx = min(1.0, max(0.0, (fx + fw / 2.0) / w))
                    cy = min(1.0, max(0.0, (fy + fh / 2.0) / h))
                    nw = min(1.0, max(0.0, fw / w))
                    nh = min(1.0, max(0.0, fh / h))
                    results.append((round(t, 3), cx, cy, nw, nh))
    finally:
        try:
            import shutil as _sh
            _sh.rmtree(tmpdir, ignore_errors=True)
        except OSError:
            pass
    return results


def _median(values):
    v = sorted(values)
    n = len(v)
    if not n:
        return 0.0
    mid = n // 2
    return v[mid] if n % 2 else (v[mid - 1] + v[mid]) / 2.0


def smooth_face_track(samples, window=7, deadzone_frac=0.035):
    """E9: turn raw per-sample detections into a CALM camera move.

    Raw YuNet boxes wobble a few pixels every sample, which reads as a camera
    drifting on its own instead of following the speaker. A MEDIAN filter is
    used rather than a mean: a median removes that noise completely while still
    snapping to the new position when the person genuinely moves (a mean would
    smear a real move into a slow, wrong drift).

    A small deadzone then holds the frame perfectly still through any residual
    sub-pixel wobble, so a seated talker gets a locked-off shot.

    Returns [(t, cx, cy), ...]."""
    if not samples:
        return []
    n = len(samples)
    half = max(1, window // 2)

    def med_series(vals):
        out = []
        for i in range(n):
            lo, hi = max(0, i - half), min(n, i + half) + 1
            out.append(_median(vals[lo:hi]))
        return out

    med_x = med_series([s[1] for s in samples])
    med_y = med_series([s[2] for s in samples])

    out = []
    held_x, held_y = med_x[0], med_y[0]
    for i, smp in enumerate(samples):
        t = smp[0]          # samples are (t, cx, cy, w, h) — only t is needed here
        # snap to the filtered target only when it meaningfully differs
        if abs(med_x[i] - held_x) > deadzone_frac:
            held_x = med_x[i]
        if abs(med_y[i] - held_y) > deadzone_frac:
            held_y = med_y[i]
        out.append((t, held_x, held_y))
    return out


# ffmpeg's expression evaluator gives out at roughly 100 LEVELS OF if()
# NESTING (96 works, 100 fails on 6.1 — measured, not guessed). That is a
# limit on DEPTH, not on length: a flat 3000-term expression parses fine. The
# crop-x expression below is built as a FLAT sum of ramps, so its depth is
# O(1) no matter how long the track is; MAX_TRACK_POINTS remains the point
# budget that keeps the expression small.
MAX_TRACK_POINTS = 80

# Structural ceilings for the emitted expression (both re-checked before
# returning). Depth is what ffmpeg actually enforces; the term cap keeps the
# expression compact without ever being the thing that breaks a render.
MAX_EXPR_TERMS = 900
MAX_EXPR_DEPTH = 20


def _expr_depth(expr):
    """Deepest parenthesis nesting in `expr` — ffmpeg's hard limit is depth."""
    depth = best = 0
    for ch in expr:
        if ch == "(":
            depth += 1
            best = max(best, depth)
        elif ch == ")":
            depth -= 1
    return best


def _track_triples(track):
    """Normalise any track shape to [(t, cx, cy), ...] sorted by time.

    Samples are (t, cx, cy) triples from smooth_face_track(), but the detector
    hands back (t, cx, cy, w, h) and old caches may hold only (t, cx). Every
    consumer below unpacks triples — accepting all three shapes is what stops
    a tuple-shape mismatch from taking the whole render down."""
    out = []
    for s in (track or []):
        try:
            t = float(s[0])
            cx = float(s[1])
        except (TypeError, ValueError, IndexError):
            continue
        if not (math.isfinite(t) and math.isfinite(cx)):
            continue
        cy = 0.5
        if len(s) > 2:
            try:
                cy = float(s[2])
                if not math.isfinite(cy):
                    cy = 0.5
            except (TypeError, ValueError):
                cy = 0.5
        out.append((t, cx, cy))
    out.sort(key=lambda s: s[0])
    return out


def _decimate_track(points, max_points=MAX_TRACK_POINTS):
    """Reduce a track to at most `max_points` samples, keeping first and last.

    Points closer together than the step implied by the budget are thinned
    out first (the curve between them is nearly straight anyway); only if
    that is not enough does a uniform stride take over. Every input point is
    (t, value)."""
    pts = sorted(points, key=lambda p: p[0])
    if len(pts) <= max_points:
        return list(pts)
    if max_points <= 1:
        return [pts[0]]
    if max_points == 2:
        return [pts[0], pts[-1]]
    span = max(1e-6, pts[-1][0] - pts[0][0])
    min_gap = span / float(max_points - 1)
    keep = [pts[0]]
    for pt in pts[1:-1]:
        if pt[0] - keep[-1][0] >= min_gap * 0.5:
            keep.append(pt)
    if len(keep) < max_points:
        keep.append(pts[-1])
    else:
        keep[-1] = pts[-1]
    if len(keep) <= max_points:
        return keep
    step = (len(keep) - 1) / float(max_points - 1)
    picked = [keep[int(round(i * step))] for i in range(max_points)]
    picked[0], picked[-1] = keep[0], keep[-1]
    return picked


def _box_smooth(values, radius):
    """Two passes of a box filter with edge replication = a triangular kernel.

    A triangular kernel rounds a direction change into an ease instead of
    leaving the hard corner a single box filter would. Edge replication (not
    zero padding) stops the ends sagging toward zero. It does NOT by itself
    pin the endpoints — the caller re-anchors the first and last value to the
    real target, so the crop sits exactly on the face on the clip's first and
    last frame. A constant input stays exactly constant, so a still face can
    never be made to drift."""
    n = len(values)
    if n == 0 or radius <= 0:
        return list(values)
    out = list(values)
    for _ in range(2):
        prefix = [0.0]
        for v in out:
            prefix.append(prefix[-1] + v)
        nxt = []
        for i in range(n):
            lo_idx, hi_idx = i - radius, i + radius
            total = 0.0
            if lo_idx < 0:
                total += -lo_idx * out[0]
                lo_idx = 0
            if hi_idx > n - 1:
                total += (hi_idx - (n - 1)) * out[-1]
                hi_idx = n - 1
            total += prefix[hi_idx + 1] - prefix[lo_idx]
            nxt.append(total / float(2 * radius + 1))
        out = nxt
    return out


def _hold_deadzone(samples, dz_px):
    """Drop samples that stay within `dz_px` of the last KEPT position.

    This is the "locked-off shot" rule: while the speaker stays inside a small
    band the crop does not move at all. The comparison is against the kept
    position, not the previous sample, so a slow creep eventually trips the
    band and a move starts — it just never produces per-sample jitter."""
    if not samples:
        return []
    held = [samples[0]]
    for t, x in samples[1:]:
        if abs(x - held[-1][1]) >= dz_px:
            held.append((t, x))
    if len(held) < len(samples) and abs(samples[-1][1] - held[-1][1]) >= dz_px * 0.5:
        held.append(samples[-1])
    return held


def _sample_polyline(nodes, times):
    """Linearly interpolate the (t, value) polyline at the given times."""
    out = []
    j = 0
    n = len(nodes)
    for t in times:
        while j < n - 2 and nodes[j + 1][0] < t:
            j += 1
        t0, v0 = nodes[j]
        t1, v1 = nodes[min(j + 1, n - 1)]
        if t1 - t0 < 1e-9:
            out.append(v1)
        else:
            u = (t - t0) / (t1 - t0)
            u = 0.0 if u < 0.0 else (1.0 if u > 1.0 else u)
            out.append(v0 + (v1 - v0) * u)
    return out


def build_face_track_filter(track, src_w, src_h, out_w=1080, out_h=1920,
                            deadzone=0.06, clip_start=0.0, clip_end=None, fps=30.0,
                            max_points=MAX_TRACK_POINTS, smooth_secs=0.5,
                            max_terms=MAX_EXPR_TERMS):
    """E9: emit an ffmpeg crop-x expression that follows the face horizontally.

    Vertical framing stays centred (standard for 9:16 reframes). The crop x is
    clamped to [0, src_w - crop_w], so the crop can never leave the source.

    `track` carries ABSOLUTE source timestamps and normalised centres —
    (t, cx, cy), (t, cx, cy, w, h) and (t, cx) are all accepted. Only samples
    inside [clip_start, clip_end] are used; times are rebased so t=0 is the
    clip's first frame.

    What makes it read as a podcast reframe rather than a jump-cut camera:
      1. the centres are smoothed with a triangular filter, so per-sample
         detector wobble never reaches the camera;
      2. a deadzone holds the crop perfectly still while the face is still;
      3. the held positions are smoothed AGAIN, so a slow pan glides instead
         of stair-stepping through the deadzone;
      4. the curve is emitted as ONE flat expression, never a nested chain:
             x = x0 + Σᵢ if(t ≥ τᵢ₋₁, Δxᵢ·min(1, (t−τᵢ₋₁)/Δτᵢ), 0)
         Each term is a ramp that is exactly 0 before it starts and exactly
         Δxᵢ once it finishes, so the partials telescope into a continuous,
         easing crop-x — no stepped jumps between samples. Its nesting depth
         is ~5 for ANY number of points, so the ~100-level evaluator ceiling
         cannot be hit; depth and term count are re-checked before returning.

    Returns None when there is nothing to follow (empty track, or a source
    already narrow enough that the crop cannot move). ONE usable sample
    returns a plain static `crop=w:h:x:0` with no expression at all."""
    src_w_f = float(src_w or 0.0)
    src_h_f = float(src_h or 0.0)
    if src_w_f <= 0 or src_h_f <= 0:
        return None
    crop_w = int(round(src_h_f * out_w / out_h))
    crop_w = max(2, min(crop_w, int(src_w_f)))
    src_h_i = int(src_h_f)
    max_x = int(src_w_f) - crop_w
    if max_x <= 0:
        return None
    max_x_f = float(max_x)

    triples = _track_triples(track)
    if not triples:
        return None

    lo = float(clip_start or 0.0)
    hi = float(clip_end) if clip_end is not None else float("inf")
    if hi < lo:
        lo, hi = hi, lo
    slack = 0.02                       # allow a sample one frame past the cut

    window = [s for s in triples if lo - slack <= s[0] <= hi + slack]
    if len(window) < 2:
        # Very short clip / trimmed track: use the few samples nearest the
        # clip, in time order. These stay TRIPLES — the old code leaked the
        # raw triples through this branch and then unpacked them as pairs.
        window = sorted(triples, key=lambda s: abs(s[0] - lo))[:4]
        window.sort(key=lambda s: s[0])

    def _static(x):
        return f"crop={crop_w}:{src_h_i}:{int(round(max(0.0, min(max_x_f, x))))}:0"

    # REBASE TO CLIP TIME. Track timestamps are absolute in the source, but
    # the crop expression is evaluated against ffmpeg's 't', which restarts at
    # 0 for every rendered clip (the renderer seeks with -ss). Mixing the two
    # put every sample outside the clip's timeline: the crop sat frozen at its
    # first position and the whole pan was silently lost.
    t0 = lo if lo < float("inf") else 0.0

    # Target crop-x per sample, clamped into the source frame.
    samples = []
    for t, cx, _cy in window:
        lt = max(0.0, t - t0)
        x = max(0.0, min(max_x_f, cx * src_w_f - crop_w / 2.0))
        if samples and abs(lt - samples[-1][0]) < 1e-6:
            samples[-1] = (lt, x)        # one position per timestamp
        else:
            samples.append((lt, x))
    if not samples:
        return None
    if len(samples) == 1:
        return _static(samples[0][1])

    # (1) smooth the raw centres. Radius is a DURATION converted through the
    # track's own sampling rate, so it behaves the same at 1 fps or 4 fps.
    # Keep the RAW first/last targets: the smoothing filters below relax their
    # ends toward their neighbours, and step (2) appended the raw last sample
    # after the anchor was computed, so the shot could open ~smooth_secs
    # (~10 px on a 405 px crop) behind a face that walks in a straight line the
    # whole time. Both ends are re-pinned to these exact targets below.
    start_target = samples[0][1]
    end_target = samples[-1][1]
    span = samples[-1][0] - samples[0][0]
    rate = (len(samples) - 1) / span if span > 1e-6 else 1.0
    radius = int(round(max(0.0, float(smooth_secs)) * rate))
    radius = max(0, min(radius, max(1, len(samples) // 3)))
    if radius:
        smoothed = _box_smooth([s[1] for s in samples], radius)
        samples = [(samples[i][0], max(0.0, min(max_x_f, smoothed[i])))
                   for i in range(len(samples))]
        # Re-pin to the real targets BEFORE the deadzone. Pinning afterwards
        # would hide the real first/last positions, making _hold_deadzone's
        # final check (it drops the last sample when the tail is still) see a
        # zero delta and drop it — which is what let the shot drift off a face
        # that was still at the end of the clip.
        samples[0] = (samples[0][0], start_target)
        samples[-1] = (samples[-1][0], end_target)

    # (2) deadzone: a still face yields exactly one position.
    dz_px = max(1.0, float(deadzone) * max_x_f)
    held = _hold_deadzone(samples, dz_px)
    if len(held) <= 1:
        return _static(held[0][1] if held else samples[0][1])

    # (3) smooth the held positions again so a slow pan does not stair-step
    # through the deadzone. The dense grid is the original sample times.
    grid_times = [t for t, _x in samples]
    eased_vals = _sample_polyline(held, grid_times)
    # A very sparse track (a handful of samples) has no curve to smooth — the
    # filter would just round off the only real positions it contains.
    radius2 = max(1, int(round(max(0.5, float(smooth_secs) * 0.7) * rate)))
    radius2 = min(radius2, len(grid_times) // 4)
    if len(grid_times) < 5:
        radius2 = 0
    eased_vals = _box_smooth(eased_vals, radius2)
    # Re-anchor the ends: a symmetric filter relaxes the first/last values
    # toward their neighbours, which would start the shot slightly off the
    # face. The clip's first frame and its final resting point are exact.
    eased_vals[0] = start_target
    eased_vals[-1] = end_target
    nodes = [(grid_times[i], max(0.0, min(max_x_f, eased_vals[i])))
             for i in range(len(grid_times))]

    # Extend the final position to the end of the clip (still in clip time).
    if hi != float("inf"):
        clip_len = max(0.0, hi - t0)
        if clip_len - nodes[-1][0] > 0.1:
            nodes.append((clip_len, nodes[-1][1]))

    # (4) honour the point budget, then emit the curve the nodes describe.
    # The nodes ARE the curve (already smoothed and reasonably dense), so they
    # are emitted directly. Resampling onto a fixed 12 Hz grid — as an earlier
    # revision did — quietly exploded to hundreds of terms on a long clip and
    # then tripped the term cap, turning a real pan into a static crop.
    budget = max(2, int(min(max_terms, MAX_EXPR_TERMS)))
    nodes = _decimate_track(nodes, max_points)     # the caller's point budget
    if len(nodes) - 1 > budget:                    # absolute structural ceiling
        nodes = _decimate_track(nodes, budget + 1)
    dur = nodes[-1][0] - nodes[0][0]
    if dur <= 1e-6:
        return _static(nodes[-1][1])

    # The curve must start at t=0 so the first frame is already framed right.
    grid = [t for t, _x in nodes]
    vals = [max(0.0, min(max_x_f, x)) for _t, x in nodes]
    if grid[0] > 0.0:
        grid.insert(0, 0.0)
        vals.insert(0, vals[0])
    x0 = vals[0]

    # Each ramp must contribute EXACTLY 0 before its own start — a plain
    # if(lt(t,b), s*(t-a), dv) would evaluate to the negative pre-roll -s*a,
    # shifting the whole crop off the face. And once a ramp has completed it
    # contributes exactly dv forever, so partials telescope.
    terms = []
    for i in range(1, len(grid)):
        a = grid[i - 1]
        b = grid[i]
        dt = b - a
        dv = vals[i] - vals[i - 1]
        if dt <= 1e-6 or abs(dv) < 1e-3:
            continue                     # no movement here — costs no term
        if a <= 1e-9:
            slope = dv / dt
            terms.append(f"if(lt(t,{b:.3f}),{slope:.4f}*t,{dv:.3f})")
        else:
            # max(0, t-a) is the clamped ramp; slope = dv / dt exactly cancels it
            terms.append(f"if(gte(t,{a:.3f}),{dv:.3f}*min(1,(t-{a:.3f})/"
                         f"{dt:.3f}),0)")
    if not terms:
        return _static(x0)

    expr = f"max(0,min({max_x},{x0:.3f}" + "".join("+" + t for t in terms) + "))"
    # Safety nets for a pathological track: a static crop beats a failed render.
    if _expr_depth(expr) > MAX_EXPR_DEPTH or len(terms) > MAX_EXPR_TERMS:
        return _static(x0)
    return f"crop={crop_w}:{src_h_i}:'{expr}':0"



def prepare_face_tracking(video_path, design, project, safe_video_name, trim=None):
    """E9: run detection once and cache it on the project, so re-renders are
    instant. Stores the filter expression in design for the renderer.
    Cache is keyed per trim window so full vs trimmed runs never collide."""
    if not neo(design, "face_track"):
        return None
    if design.get("facecam_mode") == "no_face":
        return None
    trim_start = float((trim or {}).get("trim_start") or 0.0)
    trim_end = (trim or {}).get("trim_end")
    trim_end_f = float(trim_end) if trim_end is not None else None
    trim_meta = {"start": trim_start, "end": trim_end_f}
    # NOTE: project.analysis() creates the path as a DIRECTORY, so the filename
    # must not be passed to it — pass only the folder, then join the file.
    if trim_end_f is not None:
        cache_name = f"{safe_video_name}__trim_{trim_start:.2f}-{trim_end_f:.2f}.json"
    else:
        cache_name = f"{safe_video_name}__full.json"
    cache = os.path.join(project.analysis("facecam"), cache_name)
    sig = file_signature(video_path)
    track = None
    try:
        with open(cache, "r", encoding="utf-8") as f:
            data = json.load(f)
        if (isinstance(data, dict)
                and data.get("signature") == sig
                and data.get("trim") == trim_meta):
            track = data.get("track") or []
            print(f"    ♻️ Reusing cached face track ({len(track)} sample(s)).")
    except (OSError, json.JSONDecodeError):
        pass

    if track is None:
        print("\n🙂 Detecting faces for face-tracked reframing...")
        raw = detect_face_centres(video_path, start=trim_start, end=trim_end_f)
        if raw is None:
            return None
        track = smooth_face_track(raw)
        print(f"    ✅ Face found in {len(track)} sample(s).")
        try:
            with open(cache, "w", encoding="utf-8") as f:
                json.dump({"signature": sig, "trim": trim_meta, "track": track}, f)
        except OSError:
            pass

    if not track:
        print("    ⚠️ No face detected anywhere — keeping the static crop "
              "(a tracker with nothing to follow would drift randomly).")
        return None

    src_w, src_h = probe_dimensions(video_path)
    if not src_w or not src_h:
        return None
    # Keep the TRACK, not one frozen expression: every clip starts at a
    # different timestamp and needs its own crop window.
    design["_face_track"] = track
    design["_face_src"] = (src_w, src_h)
    design["_face_crop"] = build_face_track_filter(
        track, src_w, src_h, clip_start=trim_start)
    return design.get("_face_crop")


def _scene_in_span(scenes, start, end, guard=0.35):
    """True if a visual transition happens within [start-guard, end+guard]."""
    return any(start - guard <= t <= end + guard for t in (scenes or []))


def load_pauses(project, video_path, ai_settings, trim):
    """Cached pause map in transcript-local time, keyed like the transcript (A3).

    Detection runs on the full source video (reliable ffmpeg timestamps), then
    spans are shifted/clipped into the trimmed clip's local timebase. Cached
    entries carry a timebase marker so old absolute-time caches are ignored."""
    path = _transcript_cache_path(project, video_path, ai_settings, trim).replace(
        ".json", "__pauses.json")
    sig = file_signature(video_path)
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if (isinstance(data, dict)
                and data.get("signature") == sig
                and data.get("timebase") == "trim_local_v2"):
            return data.get("pauses") or []
    except (OSError, json.JSONDecodeError):
        pass
    t_start = float((trim or {}).get("trim_start") or 0.0)
    t_end = (trim or {}).get("trim_end")
    limit = (float(t_end) - t_start) if t_end is not None else None
    raw = detect_pauses(video_path)
    pauses = []
    for s, e in raw:
        local_start = max(0.0, float(s) - t_start)
        local_end = float(e) - t_start
        if limit is not None:
            local_start = max(0.0, min(limit, local_start))
            local_end = max(0.0, min(limit, local_end))
        if local_end - local_start > 0.001:
            pauses.append([local_start, local_end])
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"signature": sig,
                       "timebase": "trim_local_v2",
                       "pauses": pauses}, f)
    except OSError:
        pass
    return pauses


def load_scenes(project, video_path, ai_settings, trim):
    """Cached visual-transition map (D1), keyed like the pause map.

    detect_scene_changes() existed but nothing ever called it, so the dead-air
    planner's "never cut through a deliberate transition" rule could never fire
    (`scenes` was always None). This loader makes that rule reachable, cached so
    a long VOD is only scanned once. Detection runs on the full source video,
    then timestamps are shifted into the trimmed clip's local timebase; cached
    entries carry a timebase marker so old absolute-time caches are ignored."""
    path = _transcript_cache_path(project, video_path, ai_settings, trim).replace(
        ".json", "__scenes.json")
    sig = file_signature(video_path)
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if (isinstance(data, dict)
                and data.get("signature") == sig
                and data.get("timebase") == "trim_local_v2"):
            return data.get("scenes") or []
    except (OSError, json.JSONDecodeError):
        pass
    t_start = float((trim or {}).get("trim_start") or 0.0)
    t_end = (trim or {}).get("trim_end")
    limit = (float(t_end) - t_start) if t_end is not None else None
    raw = detect_scene_changes(video_path)
    scenes = []
    for t in raw:
        local = float(t) - t_start
        if local >= 0.0 and (limit is None or local <= limit):
            scenes.append(local)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"signature": sig,
                       "timebase": "trim_local_v2",
                       "scenes": scenes}, f)
    except OSError:
        pass
    return scenes


def snap_to_pause(t, pauses, max_shift=1.5):
    """Move a CUT onto nearby silence so it never lands mid-word (A3).

    A cut is either a clip START (speech should resume → use a pause END) or a
    clip END (speech has just stopped → use a pause START). We pick whichever
    boundary is closest to `t` within `max_shift` seconds; no silence nearby
    means the cut is left exactly where the AI put it."""
    if not pauses:
        return t
    best, best_d = t, max_shift + 1e-9
    for st, en in pauses:
        d_start, d_end = abs(en - t), abs(st - t)   # resume point / stop point
        if d_start < best_d:
            best, best_d = en, d_start
        if d_end < best_d:
            best, best_d = st, d_end
    return best


def fmt_timecode(seconds):
    """Seconds → MM:SS (or H:MM:SS) for the review screen."""
    try:
        t = max(0.0, float(seconds))
    except (TypeError, ValueError):
        return "00:00"
    h, rem = divmod(int(t), 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def _word_text(words):
    return " ".join(w["word"] for w in words).strip()


def transcript_window(all_words, st, et, max_words=60):
    """Readable transcript text for [st, et] (used by the review screen)."""
    sel = [w for w in all_words if w["end"] > st and w["start"] < et]
    txt = _word_text(sel)
    if len(sel) > max_words:
        return txt[:600] + " …"
    return txt


def words_between(all_words, st, et):
    return [w for w in all_words if w["end"] > st and w["start"] < et]


def last_word_ends_sentence(all_words, et, lookback=1.0):
    """True when the final word at/just before `et` finishes a sentence."""
    best = None
    for w in all_words:
        if w["end"] <= et + 1e-6:
            best = w
        else:
            break
    if best is None:
        return False
    return best["word"].strip().endswith((".", "!", "?", '"', "…"))


def next_sentence_end(all_words, et, max_extra=8.0):
    """A5: first sentence-terminating word end after et (bounded)."""
    for w in all_words:
        if w["end"] > et and w["end"] - et <= max_extra:
            if w["word"].strip().endswith((".", "!", "?", '"', "…")):
                return w["end"]
        if w["end"] > et + max_extra:
            break
    return None


def clip_text_for_ai(all_words, st, et, limit_chars=1200):
    txt = _word_text(words_between(all_words, st, et))
    return txt[:limit_chars]


# ================= 6. SHARED CORE: AI TYPO CORRECTOR =================
def correct_clip_captions(clip_words, text_model):
    """Word-count-locked LLM proofreading: applies fixes ONLY if the LLM returns
    exactly N words, preserving the 1:1 word↔timestamp mapping."""
    if not clip_words:
        return clip_words
    raw_text = " ".join(w["word"] for w in clip_words)
    word_count = len(clip_words)
    prompt = (
        "You are an expert transcript proofreader.\n"
        "Fix typos, grammar, casing, and context errors in this spoken text.\n\n"
        "CRITICAL RULES:\n"
        f"1. You MUST return exactly {word_count} words. Do NOT add, remove, split, or merge words.\n"
        "2. If a word is just a filler or stutter, leave it as is to preserve timestamps.\n"
        "3. Return ONLY a valid JSON array of strings containing the corrected words.\n"
        'Example output: ["I", "am", "testing", "this"]\n\n'
        f"Input Text:\n{raw_text}"
    )
    try:
        resp = nano_gpt_chat([{"role": "user", "content": prompt}],
                             text_model, temperature=0.2, timeout=45)
        parsed = extract_json(resp, "array")
        if isinstance(parsed, list) and len(parsed) == word_count:
            for i in range(word_count):
                clip_words[i]["word"] = str(parsed[i])
    except RuntimeError as e:
        print(f"    ⚠️ Typo correction skipped ({e}). Keeping raw Whisper words.")
    return clip_words

# ================= 9. SHARED CORE: WEB SEARCH / PDF / VISION =================
def headless_web_search(query, max_results=3):
    """Headless Firefox scraping DuckDuckGo's JS-free HTML endpoint."""
    if not PLAYWRIGHT_OK:
        return "No recent web data could be fetched (playwright not installed)."
    print(f"    🌐 Running headless web search: '{query}'")
    results_text = ""
    try:
        with sync_playwright() as p:
            browser = p.firefox.launch(headless=True)
            page = browser.new_page()
            search_url = f"https://html.duckduckgo.com/html/?q={urllib.parse.quote(query)}"
            page.goto(search_url, timeout=30000)
            page.wait_for_selector(".result", timeout=10000)
            results = page.locator(".result").all()
            count = 0
            for res in results:
                if count >= max_results:
                    break
                try:
                    title = res.locator(".result__title").inner_text().strip()
                    url = res.locator(".result__url").inner_text().strip()
                    snippet = res.locator(".result__snippet").inner_text().strip()
                    results_text += (f"\n--- Result {count + 1} ---\nTitle: {title}\n"
                                     f"URL: {url}\nSnippet: {snippet}\n")
                    count += 1
                except Exception:
                    continue
            browser.close()
    except Exception as e:
        print(f"    ⚠️ Web search failed: {e}")
        return "No recent web data could be fetched."
    if not results_text.strip():
        return "No relevant recent web data found."
    return results_text


def _project_assets_dir(project_root):
    """assets/ (new layout) or Assets/ (legacy) — whichever exists; creates assets/."""
    for name in (P_ASSETS, "Assets"):
        cand = os.path.join(project_root, name)
        if os.path.isdir(cand):
            return cand
    out = os.path.join(project_root, P_ASSETS)
    os.makedirs(out, exist_ok=True)
    return out


def _project_brief_files(project_root):
    """All campaign PDFs, from brief/ AND the project root (legacy compatible)."""
    found = []
    for base in (os.path.join(project_root, P_BRIEF), project_root):
        if os.path.isdir(base):
            for f in sorted(os.listdir(base)):
                if f.lower().endswith(".pdf"):
                    full = os.path.join(base, f)
                    if full not in found:
                        found.append(full)
    return found


def extract_pdf_context(project_path, text_model, project_name, video_intent, regenerate=False):
    context_file = os.path.join(project_path, P_ANALYSIS, "blueprint.txt")
    legacy_ctx = os.path.join(project_path, "Whop_Guidelines_Context.txt")
    if not os.path.isdir(os.path.join(project_path, P_ANALYSIS)):
        os.makedirs(os.path.join(project_path, P_ANALYSIS), exist_ok=True)
    if not os.path.exists(context_file) and os.path.exists(legacy_ctx):
        context_file = legacy_ctx   # reuse an existing legacy blueprint

    if not regenerate and os.path.exists(context_file):
        print("\n✅ Reusing cached campaign blueprint.")
        with open(context_file, "r", encoding="utf-8") as f:
            return f.read()

    print(f"\n📄 Generating new AI blueprint for project: {project_name}")
    raw_text = ""
    if not PYPDF_OK:
        print("⚠️ 'pypdf' not installed — skipping PDF reading (web search context only).")
    else:
        pdfs = _project_brief_files(project_path)
        if not pdfs:
            print("⚠️ No PDF guidelines found. Proceeding with Web Search context only.")
        for pdf_full in pdfs:  # read ALL PDFs
            print(f"📄 Reading PDF: {os.path.basename(pdf_full)}...")
            try:
                reader = PdfReader(pdf_full)
                for page in reader.pages:
                    raw_text += page.extract_text() + "\n"
            except Exception as e:
                print(f"❌ Failed to read {os.path.basename(pdf_full)}: {e}")

    search_query = f"{project_name} {video_intent} latest trends news updates"
    web_context = headless_web_search(search_query)

    print(f"🧠 Asking AI ('{text_model}') to synthesize Guidelines & Trends into a blueprint...")
    prompt = (
        "You are an expert marketing strategist. Synthesize the following two sources of "
        "information into a single, comprehensive video blueprint summary. Focus strictly on "
        "what a video editor needs to know: brand messaging, strict rules, do's/don'ts, and "
        "current trends/hooks.\n\n"
        f"SOURCE 1: CAMPAIGN GUIDELINES (PDF)\n{raw_text[:25000] if raw_text else 'None provided.'}\n\n"
        f"SOURCE 2: LIVE WEB TRENDS\n{web_context}\n\n"
        "Keep your output concise, highly structured (bullet points), and focused purely on "
        "actionable editing requirements."
    )
    try:
        summary = nano_gpt_chat([{"role": "user", "content": prompt}],
                                text_model, temperature=0.3, timeout=60)
        with open(context_file, "w", encoding="utf-8") as f:
            f.write(summary)
        print(f"✅ Campaign blueprint saved to '{os.path.join(P_ANALYSIS, 'blueprint.txt')}'.")
        return summary
    except RuntimeError as e:
        print(f"❌ AI Context generation failed: {e}")
        return raw_text[:2000] if raw_text else "No context available."


def describe_asset_with_vision(asset_path):
    """Vision-describe an image/video asset; videos & GIFs get their first frame pulled."""
    print(f"    🤖 AI Vision analyzing: {os.path.basename(asset_path)}...")
    target_image, temp_img = asset_path, None
    if asset_path.lower().endswith((".mp4", ".mov", ".webm", ".avi", ".gif")):
        temp_img = temp_path("temp_vision_frame_*.jpg")
        run_ffmpeg(["ffmpeg", "-y", "-i", asset_path, "-vframes", "1", "-q:v", "2", temp_img],
                   label="vision frame extraction")
        target_image = temp_img if os.path.exists(temp_img) else None

    if not target_image or not os.path.exists(target_image):
        return f"Asset filename: {os.path.basename(asset_path)}"

    try:
        with open(target_image, "rb") as img_file:
            b64_str = base64.b64encode(img_file.read()).decode("utf-8")
        ext = "jpeg" if target_image.lower().endswith((".jpg", ".jpeg")) else "png"
        messages = [{
            "role": "user",
            "content": [
                {"type": "text", "text": "Describe this image concisely (1-2 sentences). Focus "
                 "purely on what it is visually. This acts as metadata for a video editor "
                 "placing assets."},
                {"type": "image_url",
                 "image_url": {"url": f"data:image/{ext};base64,{b64_str}"}},
            ],
        }]
        return nano_gpt_chat(messages, VISION_MODEL, temperature=0.2,
                            timeout=60, max_tokens=80)
    except RuntimeError as e:
        print(f"    ⚠️ Vision AI failed: {e}")
        return f"Asset filename: {os.path.basename(asset_path)}"
    finally:
        if temp_img and os.path.exists(temp_img):
            os.remove(temp_img)


def get_available_assets_with_descriptions(project_path):
    assets_dir = _project_assets_dir(project_path)
    desc_dir = os.path.join(project_path, P_ANALYSIS, "asset_descriptions")
    os.makedirs(desc_dir, exist_ok=True)
    asset_files = sorted(f for f in os.listdir(assets_dir) if f.lower().endswith(ASSET_EXTS))
    asset_details = []
    for asset in asset_files:
        base_name = os.path.splitext(asset)[0]
        desc_file = os.path.join(desc_dir, f"{base_name}.txt")
        legacy_desc = os.path.join(project_path, f"TEMP_DESC_{base_name}.txt")
        if not os.path.exists(desc_file) and os.path.exists(legacy_desc):
            desc_file = legacy_desc   # honour a legacy description
        needs_ai = True
        if os.path.exists(desc_file):
            with open(desc_file, "r", encoding="utf-8") as f:
                needs_ai = "[NEEDS DESCRIPTION]" in f.read()
        if needs_ai:
            ai_desc = describe_asset_with_vision(os.path.join(assets_dir, asset))
            with open(desc_file, "w", encoding="utf-8") as f:
                f.write(ai_desc)
        with open(desc_file, "r", encoding="utf-8") as f:
            description = f.read().strip()
        asset_details.append({"filename": asset, "description": description})
    return asset_details


# ================= 10. SHARED: TTS =================
def generate_local_tts(text, output_wav, voice_id):
    print(f"🎙️ Generating TTS audio ({voice_id})...")
    clean_text = text.replace('"', "").replace("'", "")
    try:
        ok = run_ffmpeg(["edge-tts", "--voice", voice_id, "--rate=+5%",
                         "--text", clean_text, "--write-media", output_wav],
                        label="edge-tts")
        if not ok:
            raise RuntimeError("edge-tts returned an error")
        temp_convert = output_wav + "_temp.wav"
        run_ffmpeg(["ffmpeg", "-y", "-i", output_wav, "-acodec", "pcm_s16le",
                    "-ar", "16000", "-ac", "1", temp_convert], label="TTS normalize")
        os.replace(temp_convert, output_wav)
        return True
    except RuntimeError:
        print("⚠️ Edge-TTS failed. Falling back to built-in pyttsx3 offline engine...")
        try:
            import pyttsx3
            engine = pyttsx3.init()
            engine.save_to_file(clean_text, output_wav)
            engine.runAndWait()
            temp_convert = output_wav + "_temp.wav"
            run_ffmpeg(["ffmpeg", "-y", "-i", output_wav, "-acodec", "pcm_s16le",
                        "-ar", "16000", "-ac", "1", temp_convert], label="TTS normalize")
            os.replace(temp_convert, output_wav)
            return True
        except Exception as ex:
            print(f"❌ Critical Error: Both TTS engines failed. ({ex})")
            return False


# ================= 10B. CREDITS / SOURCE ATTRIBUTION =================
CREDITS_TEMPLATE_FILE = "Credits Template.txt"


def load_credits_template():
    """The credits block, read from CREDITS_TEMPLATE_FILE next to this program.

    Returns the template text, or "" when the file is missing. Kept as a file
    (not embedded) so the user can reword the disclaimer without editing code."""
    path = os.path.join(BASE_DIR, CREDITS_TEMPLATE_FILE)
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def _fill_creator_slot(line, name):
    """Insert name straight after the template's existing "@", dropping the
    padding spaces. The template already carries the "@", so the user only ever
    types the NAME. Done as one splice so the name can never be doubled."""
    idx = line.find("@")
    if idx == -1:
        return line
    rest = line[idx + 1:].lstrip()
    return line[:idx + 1] + name + (" " + rest if rest else "")


def build_credits_text(creator_name):
    """The single credit line that goes on the video.

    Only the FIRST line of Credits Template.txt is used:
        "OG Creator - @  | Clipped by - Leons Clips"
    The rest of that file (the fan-edit disclaimer) is not part of the credit.

    The template already contains the "@", so creator_name is a bare NAME.
    An @ the user types anyway is stripped, and the name is spliced in once so
    it can never come out doubled."""
    template = load_credits_template()
    name = (creator_name or "").strip().lstrip("@").strip()
    first = next((ln.strip() for ln in template.splitlines() if ln.strip()), "")
    if not first:
        return f"OG Creator - @{name}" if name else ""
    return _fill_creator_slot(first, name) if name else first


def _fmt_eta(seconds):
    """E12: human ETA string."""
    s = int(max(0, seconds))
    if s < 60:
        return f"{s}s"
    m, s = divmod(s, 60)
    if m < 60:
        return f"{m}m {s:02d}s"
    h, m = divmod(m, 60)
    return f"{h}h {m:02d}m"

# ============ 13B. NEO FEATURE LAYER (all opt-in, defaults preserve output) ============
NEO_DEFAULTS = {
    "hw_encoder": "cpu",        # cpu | auto | nvenc | qsv
    "music_path": "",           # background music file ("" = none)
    "music_volume": 0.12,       # music level under the voice
    "music_duck": True,         # duck music while the voice is speaking
    "sfx_cues": [],             # [{"path","at","volume"}] timed sound cues
    "sfx_enabled": False,       # master switch for SFX / meme sound cues
    "lut_path": "",             # .cube 3D LUT ("" = none)
    "film_grain": 0,            # 0 = off, 1-20 = noise strength
    "srt_sidecar": False,       # write a .srt next to every rendered clip
    "clip_manifest": False,     # write clip_manifest.json per output folder
    "qa_gate": False,           # verify rendered duration / streams
    "snap_sentences": True,     # snap AI clip cuts onto silence (A3)
    "dead_air": False,          # remove long internal silences (A7)
    "review_clips": True,       # review/edit cuts before rendering (A6)
    "reuse_transcript": True,   # reuse cached transcript (C1/C2)
    "skip_rendered": False,     # skip clips already rendered (C7)
    "keyword_style": "off",     # E10 off | scale | color | box  (opt-in)
    "keyword_ai": True,         # E10 pick keywords with the AI (else heuristic)
    "facecam_mode": "no_face",  # E9 no_face | gameplay | facecam | podcast
    "face_track": False,        # E9 follow the speaker's face while reframing
    "save_frames": False,       # save 720p timestamped screenshots for review
    "frame_interval": 2.0,      # seconds between saved screenshots
    # Cold Open is the ONLY user-facing hook toggle. Internally it is
    # stored as BOTH keys so older saved projects and preset files keep
    # working: the UI asks once and sets both to the same value.
    #   strict_hook -> punchy timestamps, frame-1 zoom, impact sound, aggressive
    #                  dead air, the 3-second hook prompt rule
    #   cold_open   -> the 1-2s teaser replayed at 0:00 before the clip
    # Setting either flag to True via a hand-edited preset file activates the
    # whole engine (load_preset_file() normalises the two keys).
    "strict_hook": False,
    "cold_open": False,
    # ---- Presentation / layout / FX defaults (public design keys) ----
    "crop_mode": "1",
    "color_theme": "1",
    "caption_mode": "1",
    "caption_pos": "1",
    "caption_shift": 0,
    "hook_style": "1",
    "color_grade": False,
    "blur_method": "optimized",
    "matte_mode": "off",
    "audio_edit": "none",
    "audio_mastering": "none",
    "wm_text": "",
    "wm_pos": "1",
    "wm_style": "1",
    "fx_mode": "none",
    "zoom_level": 1.35,
    "zoom_style": "hard",
    "zoom_vision": True,
    "zoom_vision_assist": False,
    "fx_autodetect": True,
    "cam_corner": "bottom_left",
    "cam_size": "medium",
    "split_ratio": "auto",
    "split_divider": {"thickness": 6, "color": "808080"},
    "asset_mode": "3",
    "asset_motion": "none",
    "asset_slide": 0.5,
    "asset_scale": 600,
    "web_fact_check": False,
    "web_trends": False,
    "want_frames": False,
    "keep_frames": True,
    "_sfx_ceiling": 0.70,
}


def neo(design, key):
    """Read a NEO option with its documented default."""
    return design.get(key, NEO_DEFAULTS.get(key))


def cold_open_engine(design):
    """True when EITHER cold_open or strict_hook is set.

    The UI exposes ONE toggle ("Cold Open"); both flags are set together.
    Presets edited by hand, or saved before the merge, may carry only one.
    Every consumer that cares about the hook engine calls this instead of
    reaching into the raw keys, so the two flags can never drift apart."""
    return bool((design or {}).get("cold_open")
                or (design or {}).get("strict_hook"))


def apply_neo_defaults(design):
    for k, v in NEO_DEFAULTS.items():
        design.setdefault(k, copy.deepcopy(v))
    return design


def world_ready_path(raw):
    """clean_user_path + existence check, returns '' when unusable."""
    if not raw:
        return ""
    p = clean_user_path(str(raw))
    return p if os.path.exists(p) else ""


# ---- C8: loudness measurement ----
def measure_loudness(media_path):
    """Return integrated LUFS (float) or None. Uses ebur128 in analysis mode."""
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-i", media_path, "-af",
           "ebur128=peak=true", "-f", "null", "-"]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    except (subprocess.SubprocessError, OSError):
        return None
    lufs = None
    for line in (res.stderr or "").splitlines():
        if "I:" in line and "LUFS" in line:
            try:
                lufs = float(line.split("I:")[1].split("LUFS")[0].strip())
            except (ValueError, IndexError):
                pass
    return lufs


def qa_loudness(path, target=(-16.0, -13.0)):
    """C8: warn when a render is too quiet or too hot for phone playback."""
    lufs = measure_loudness(path)
    if lufs is None:
        print("    ℹ️ QA: loudness could not be measured.")
        return None
    lo, hi = target
    mark = "✅" if lo <= lufs <= hi else "⚠️"
    print(f"    {mark} QA: {os.path.basename(path)} loudness {lufs:.1f} LUFS "
          f"(target {lo:.0f} to {hi:.0f})")
    return lufs


# ---- Post-render QA gate ----
def qa_check_render(path, expected_duration, tolerance=0.6):
    """Verify a finished file really exists, has both streams and roughly the
    duration we asked for. Returns True when it looks healthy."""
    if not os.path.exists(path) or os.path.getsize(path) < 10_000:
        print(f"    ⚠️ QA: '{os.path.basename(path)}' is missing or suspiciously small.")
        return False
    actual = get_video_duration(path)
    w, h = get_video_resolution(path)
    if actual is None:
        print(f"    ⚠️ QA: could not read duration of '{os.path.basename(path)}'.")
        return False
    ok = True
    if expected_duration and abs(actual - expected_duration) > tolerance:
        print(f"    ⚠️ QA: duration {actual:.2f}s differs from expected "
              f"{expected_duration:.2f}s (>{tolerance}s).")
        ok = False
    if not w or not h:
        print("    ⚠️ QA: no readable video stream.")
        ok = False
    if ok:
        print(f"    ✅ QA: {os.path.basename(path)} — {w}x{h}, {actual:.2f}s, looks good.")
    return ok


# ---- Clip manifest ----
def write_clip_manifest(out_dir, entries, source_label=""):
    if not entries:
        return ""
    path = os.path.join(out_dir, "clip_manifest.json")
    payload = {"generated": time.strftime("%Y-%m-%d %H:%M:%S"),
               "source": source_label,
               "clip_count": len(entries),
               "clips": entries}
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
        print(f"  📋 Manifest: {os.path.basename(path)}")
        return path
    except OSError as e:
        print(f"  ⚠️ Could not write manifest ({e}).")
        return ""


# ---- Config presets (save / load / batch) ----
CONFIG_FILENAME = "neo_config.json"


def save_config(path, payload):
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
        print(f"💾 Saved settings preset: {path}")
        return True
    except OSError as e:
        print(f"⚠️ Could not save preset ({e}).")
        return False


def load_config(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("config root must be a JSON object")
        return data
    except (OSError, json.JSONDecodeError, ValueError) as e:
        print(f"❌ Could not load config '{path}': {e}")
        return None


def merge_settings(base, override):
    """Nested dict merge used for config → settings."""
    out = dict(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = merge_settings(out[k], v)
        else:
            out[k] = v
    return out


# ---- Portable preset files (save / load / discover) --------------------------
# A preset is ONE JSON file that captures a render's full design + AI settings.
# It is human-readable (a user can open it in a text editor and see what it does)
# AND comprehensive (a program can load it back verbatim). Format:
#
#   {
#     "preset_name": "TikTok",
#     "description": "Centre crop, 3-word karaoke captions, hook banner.",
#     "saved": "2026-11-09 14:23:11",
#     "design": { ... every design key ... },
#     "ai_settings": { ... every AI setting ... }
#   }
#
# Legacy raw config files (top-level keys ARE design keys) are also accepted so
# that `save_config()`-style files keep working.

def list_preset_files(project_root=None):
    """Discover every preset file available to this project.

    Search order: <project>/presets/ first, then the program-wide presets/.
    A project preset with the same filename SHADOWS the program one, so a
    project can override a shipped preset without renaming it.

    Returns [(full_path, display_name), ...] sorted by display name."""
    seen, out = set(), []
    roots = []
    if project_root:
        roots.append(os.path.join(project_root, "presets"))
    roots.append(PRESETS_DIR)
    for root in roots:
        if not os.path.isdir(root):
            continue
        for name in sorted(os.listdir(root)):
            if name.startswith(".") or not name.lower().endswith(".json"):
                continue
            key = name.lower()
            if key in seen:
                continue           # project override wins
            full = os.path.join(root, name)
            if not os.path.isfile(full):
                continue
            seen.add(key)
            out.append((full, os.path.splitext(name)[0]))
    return out


def save_preset_file(path, design, ai_settings, name=None, description=None):
    """Write a portable, human-readable JSON preset file.

    Private (`_`-prefixed) design keys are intentionally skipped: they hold
    per-render state (plan results, face tracks, temp paths) and must not be
    carried into a preset file. Anything else that isn't JSON-serialisable is
    dropped too, so a bad value can never make save() itself crash.

    Returns True on success, False otherwise (never raises)."""
    def _safe(v):
        try:
            json.dumps(v)
            return True
        except (TypeError, ValueError):
            return False

    payload = {
        "preset_name": name or os.path.splitext(os.path.basename(path))[0],
        "description": description or "",
        "saved": time.strftime("%Y-%m-%d %H:%M:%S"),
        "design": {k: v for k, v in (design or {}).items()
                   if not k.startswith("_") and _safe(v)},
        "ai_settings": {k: v for k, v in (ai_settings or {}).items()
                        if _safe(v)},
    }
    try:
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
        print(f"💾 Saved preset: {path}")
        return True
    except OSError as e:
        print(f"⚠️ Could not save preset ({e}).")
        return False


def load_preset_file(path):
    """Load a preset file → (design, ai_settings, meta) or (None, None, None).

    `meta` carries {name, description, saved} for the summary display.
    Accepts BOTH shapes:
      - the new wrapper {"preset_name": ..., "design": {...}, "ai_settings": {...}}
      - a legacy raw config (top-level keys are design keys)

    Also normalises the cold_open / strict_hook aliases: a preset saved before
    the merge that set only one of them gets the other set to match, so loading
    it never silently drops half of the hook engine."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        print(f"❌ Could not read preset '{path}': {e}")
        return None, None, None
    if not isinstance(data, dict):
        print(f"❌ Preset '{path}' is not a JSON object.")
        return None, None, None

    if isinstance(data.get("design"), dict):
        design = dict(data["design"])
        ai = data.get("ai_settings") if isinstance(data.get("ai_settings"), dict) else {}
        meta = {"name": str(data.get("preset_name") or os.path.splitext(
                    os.path.basename(path))[0]),
                "description": str(data.get("description") or ""),
                "saved": str(data.get("saved") or "")}
    else:
        # Legacy raw config: top-level keys ARE design keys.
        wrapper_keys = ("ai_settings", "preset_name", "description", "saved")
        design = {k: v for k, v in data.items() if k not in wrapper_keys}
        ai = data.get("ai_settings") if isinstance(data.get("ai_settings"), dict) else {}
        meta = {"name": os.path.splitext(os.path.basename(path))[0],
                "description": "Legacy preset",
                "saved": str(data.get("saved") or "")}

    # Cold-open / strict-hook alias merge. The UI now exposes ONE toggle
    # ("Cold Open") that drives BOTH flags internally; a preset written
    # before that change may only carry one. Copy either way so downstream
    # code (which still uses both keys) sees a consistent state.
    if design.get("cold_open") and "strict_hook" not in design:
        design["strict_hook"] = True
    if design.get("strict_hook") and "cold_open" not in design:
        design["cold_open"] = True

    return design, ai, meta