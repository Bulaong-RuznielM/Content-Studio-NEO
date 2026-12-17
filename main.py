#!/usr/bin/env python3
"""main.py — MEGA CONTENT STUDIO NEO entry point and menu.

Four modules, one program:

    main.py    this file — CLI, menu, dispatch, project switching
    modes.py   Mode 1 (find viral moments), Mode 2 (short-form reformat),
               the question flows, dead-air cutting, resume state
    studio.py  the ASS caption engine, layouts, editor FX, audio filter graphs
    core.py    config, Project system, Nano-GPT client, ffmpeg/whisper helpers

Only TWO modes exist now. The former "Campaign / Whop" mode is gone; its
capabilities (PDF brief, live web search and fact-checking, vision-catalogued
asset overlays, TTS voiceover, multi-clip sequences) are offered as optional
extras inside both modes.

Usage:
    python main.py [--verbose] [--list-projects] [--new NAME] [--project NAME]

Environment:
    NANOGPT_API_KEY   required at runtime (there is no hardcoded key).
"""

import argparse
import os
import sys

import core
from core import (Project, clean_user_path, create_project, ensure_directories,
                  ensure_project_dirs, list_projects, require_api_key,
                  PROJECTS_DIR)
import modes


def _show_project_banner(project):
    if not project:
        return
    s = project.summary()
    mins, secs = divmod(int(s["clip_seconds"]), 60)
    print("=" * 60)
    print(f"   PROJECT: {project.name}")
    print(f"   {s['clips']} clip(s) · {mins}m{secs:02d}s of source · "
          f"{s['assets']} asset(s) · {s['renders']} render(s)")
    print(f"   {project.root}")
    print("=" * 60)


def _menu(project):
    print("\n" + "=" * 60)
    print("   MEGA CONTENT STUDIO NEO")
    print("=" * 60)
    _show_project_banner(project)
    print("  [1] FIND VIRAL MOMENTS")
    print("      The AI picks the best complete story arcs from a long video.")
    print("  [2] SHORT-FORM REFORMAT")
    print("      Keep the whole video, just make it a 9:16 short-form edit.")
    print("  [3] Switch / create project" + ("" if project else "   <- start here"))
    print("  [4] Exit")
    print("=" * 60)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="MEGA CONTENT STUDIO NEO — project-based short-form video engine")
    parser.add_argument("--verbose", action="store_true",
                        help="Print full ffmpeg commands/stderr and LLM traffic")
    parser.add_argument("--list-projects", action="store_true",
                        help="List every project and exit")
    parser.add_argument("--new", metavar="NAME",
                        help="Create a project and exit")
    parser.add_argument("--project", metavar="NAME_OR_PATH",
                        help="Open this project directly, skipping the chooser")
    args = parser.parse_args(argv)

    # VERBOSE lives in core (the ffmpeg wrappers read it there).
    core.VERBOSE = bool(args.verbose)

    core.check_dependencies()
    ensure_directories()
    gpu = core.probe_gpu_capabilities()
    print(f"   {gpu['summary']}")

    if args.list_projects:
        projects = list_projects()
        if not projects:
            print(f"No projects yet in {PROJECTS_DIR}")
        for p in projects:
            s = p.summary()
            mins, secs = divmod(int(s["clip_seconds"]), 60)
            print(f"  {p.name:40s} {s['clips']} clip(s) · {mins}m{secs:02d}s · "
                  f"{s['assets']} asset(s) · {s['renders']} render(s)")
        return 0
    if args.new:
        created = ensure_project_dirs(create_project(args.new))
        print(f"👉 Drop your source video(s) into: {created.clips_dir}")
        print(f"   Project folder: {created.root}")
        return 0

    require_api_key()

    project = None
    if args.project:
        candidate = clean_user_path(args.project)
        if os.path.isdir(candidate):
            project = Project(candidate)
        else:
            match = [p for p in list_projects() if p.name == args.project]
            if match:
                project = match[0]
        if project is None:
            print(f"❌ No such project: {args.project}")
            return 1
        ensure_project_dirs(project)

    while True:
        _menu(project)
        try:
            choice = input("Select mode: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n\n👋 Goodbye!")
            return 0

        if choice in ("1", "2"):
            if project is None:
                try:
                    project = ensure_project_dirs(core.select_project())
                except (EOFError, KeyboardInterrupt):
                    print("\n\n⏹️ Cancelled — returning to the menu.")
                    continue
            try:
                if choice == "1":
                    modes.run_viral_mode(project)
                else:
                    modes.run_short_mode(project)
            except KeyboardInterrupt:
                print("\n\n⏹️ Interrupted — returning to the menu. "
                      "Any finished clips are safe in the render folder.")
            except EOFError:
                print("\n\n⏹️ Input closed — returning to the menu.")
            continue

        if choice == "3":
            try:
                project = ensure_project_dirs(core.select_project())
            except (EOFError, KeyboardInterrupt):
                print("\n\n⏹️ Cancelled — returning to the menu.")
            continue

        print("👋 Goodbye!")
        return 0


if __name__ == "__main__":
    sys.exit(main())
