"""Headless command line interface for AI Audio Director.

Examples
--------
    python -m app.cli doctor
    python -m app.cli library-index "D:/Audio/Music" --kind music --tags "calm,piano" --license "CC-BY 4.0"
    python -m app.cli library-search "forest birds" --kind ambient
    python -m app.cli analyze demo.mp4 --project demo.aadproj
    python -m app.cli design demo.aadproj --preset cinematic --mode director
    python -m app.cli approve demo.aadproj --all          (or --approve ID1,ID2 --reject ID3)
    python -m app.cli export demo.aadproj --out exports --zip
    python -m app.cli pipeline demo.mp4 --out exports --preset documentary
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import platform
import sys
from pathlib import Path

from app.audio import io as audio_io
from app.audio.library import AudioLibrary, LibraryError
from app.core.config import AppConfig
from app.core.presets import (
    design_preset_names,
    load_mastering_presets,
    load_voice_presets,
)
from app.core.project_manager import ProjectError, ProjectManager
from app.core.util import format_clock, safe_filename
from app.exporters.premiere import ExportOptions
from app.version import APP_NAME, __version__


def _progress(enabled: bool = True):
    def callback(pct: int, msg: str) -> None:
        if enabled:
            print(f"[{int(pct):3d}%] {msg}", flush=True)

    return callback if enabled else None


def _manager() -> ProjectManager:
    return ProjectManager(AppConfig.load())


# ---------------------------------------------------------------------------
# doctor
# ---------------------------------------------------------------------------

def cmd_doctor(args) -> int:
    cfg = AppConfig.load()
    cfg.ensure_dirs()
    print(f"{APP_NAME} v{__version__}")
    print(f"Python {platform.python_version()} on {platform.system()} {platform.release()}")
    print(f"Config home: {cfg.home_dir}")
    print(f"Library DB:  {cfg.library_db}")
    print(f"Cache dir:   {cfg.cache_dir}")
    print()
    ffmpeg_ok = audio_io.ffmpeg_available(cfg.ffmpeg)
    print(f"FFmpeg:  {'OK' if ffmpeg_ok else 'MISSING'} — {cfg.ffmpeg} — {audio_io.ffmpeg_version(cfg.ffmpeg) or 'not runnable'}")
    ffprobe_ok = audio_io.ffmpeg_available(cfg.ffprobe)
    print(f"FFprobe: {'OK' if ffprobe_ok else 'MISSING'} — {cfg.ffprobe}")
    print()
    modules = {
        "numpy": "required", "cv2": "required (scene detection)", "PySide6": "required for the desktop UI",
        "faster_whisper": "optional (local speech-to-text)", "soundfile": "optional", "librosa": "optional",
        "pyloudnorm": "optional",
    }
    print("Python packages:")
    for name, note in modules.items():
        present = importlib.util.find_spec(name) is not None
        print(f"  {name:15s} {'OK' if present else 'missing':8s} ({note})")
    print()
    print("AI providers:")
    for line in cfg.status_lines():
        print(f"  {line}")
    try:
        lib = AudioLibrary(cfg.library_db, cfg)
        stats = lib.stats()
        print(f"\nLibrary: {stats['total']} assets {stats['by_kind']}")
    except Exception as exc:  # pragma: no cover
        print(f"\nLibrary: could not open ({exc})")
    return 0


# ---------------------------------------------------------------------------
# analysis / design / render / qc / export
# ---------------------------------------------------------------------------

def cmd_analyze(args) -> int:
    mgr = _manager()
    mgr.new_project(Path(args.video).stem)
    info = mgr.import_video(args.video)
    print(f"Video: {info.duration:.2f}s, {info.width}x{info.height} @ {info.fps:.2f} fps, audio={'yes' if info.has_audio else 'no'}")
    result = mgr.analyze_video(use_ai=not args.no_ai, progress=_progress(not args.quiet))
    print(f"Analysis: {len(result.scenes)} scene(s), {len(result.transcript)} transcript segment(s), mode={result.provider_info.get('mode')}")
    for scene in result.scenes:
        print(f"  #{scene.index + 1} {format_clock(scene.start)}–{format_clock(scene.end)} [{scene.environment}] emotion={scene.emotion} mood={scene.mood} importance={scene.importance:.2f}")
        print(f"      {scene.description[:150]}")
    if args.project:
        path = mgr.save_project(args.project)
        print(f"Project saved: {path}")
    return 0


def cmd_design(args) -> int:
    mgr = _manager()
    mgr.open_project(args.project)
    if mgr.project.analysis is None and not args.no_analyze:
        print("No analysis in project — running analysis first…")
        mgr.analyze_video(use_ai=not args.no_ai, progress=_progress(not args.quiet))
    design = mgr.generate_design(preset_id=args.preset, mode=args.mode, progress=_progress(not args.quiet))
    print(f"Design: preset={design.preset_id} mode={design.mode} clips={len(design.clips)}")
    for clip in sorted(design.clips, key=lambda c: (c.track, c.start)):
        print(f"  {clip.track} {clip.id} {clip.start:6.2f}–{clip.end:6.2f}s {clip.status:8s} {clip.gain_db:+5.1f} dB  {clip.name}  — {clip.reason[:90]}")
    if design.notes:
        print("Notes:")
        for note in design.notes:
            print("  -", note)
    mgr.save_project()
    print(f"Project saved: {mgr.file_path}")
    proposed = sum(1 for c in design.clips if c.status == "proposed")
    if proposed:
        print(f"Director mode: {proposed} recommendation(s) are awaiting approval and will NOT be rendered until approved.")
        print(f"  Approve all : python -m app.cli approve \"{mgr.file_path}\" --all")
        print(f"  Or per clip : python -m app.cli approve \"{mgr.file_path}\" --approve ID1,ID2 --reject ID3")
    return 0


def cmd_approve(args) -> int:
    """Approve / reject Director-mode recommendations from the command line."""
    from app.core.models import find_clip

    mgr = _manager()
    mgr.open_project(args.project)
    design = mgr.project.design
    if design is None:
        print("Error: the project has no sound design yet. Run 'design' first.", file=sys.stderr)
        return 2
    changed = 0
    if args.all:
        changed += mgr.approve_all_proposed()
    decisions: dict[str, bool] = {}
    unknown: list[str] = []
    for raw in (args.approve or "").split(","):
        clip_id = raw.strip()
        if clip_id:
            if find_clip(design, clip_id) is None:
                unknown.append(clip_id)
            else:
                decisions[clip_id] = True
    for raw in (args.reject or "").split(","):
        clip_id = raw.strip()
        if clip_id:
            if find_clip(design, clip_id) is None:
                unknown.append(clip_id)
            else:
                decisions[clip_id] = False
    if decisions:
        changed += mgr.apply_director_decisions(decisions)
    if unknown:
        print("Warning: unknown clip id(s): " + ", ".join(unknown), file=sys.stderr)
    mgr.save_project()
    approved = sum(1 for c in mgr.project.design.clips if c.status == "approved")
    proposed = sum(1 for c in mgr.project.design.clips if c.status == "proposed")
    rejected = sum(1 for c in mgr.project.design.clips if c.status == "rejected")
    print(f"Director decisions applied: {changed} clip(s) changed | approved={approved} proposed={proposed} rejected={rejected}")
    if proposed:
        print("Note: proposed clips are NOT rendered. Approve them (--all or --approve IDS) or reject them before export.")
    return 0


def cmd_render(args) -> int:
    mgr = _manager()
    mgr.open_project(args.project)
    result = mgr.render(progress=_progress(not args.quiet))
    bit_depth = args.bit_depth or mgr.project.design.master.bit_depth
    out = Path(args.out)
    audio_io.write_wav(out, result.mix, result.sample_rate, bit_depth)
    loud = result.loudness
    print(f"Final mix: {out}")
    print(f"  {loud.get('integrated_lufs')} LUFS integrated, true peak {loud.get('true_peak_db')} dBTP, LRA {loud.get('loudness_range_lu')} LU")
    print(f"  stemming: {', '.join(result.stems.keys()) or 'none'} | render time {result.render_seconds:.2f}s")
    return 0


def cmd_qc(args) -> int:
    mgr = _manager()
    mgr.open_project(args.project)
    if args.no_render:
        report = mgr.run_qc(None) if mgr.project.design is None else None
        from app.engines.quality_control import run_quality_control
        report = run_quality_control(mgr.project, None, mgr.config)
    else:
        report = mgr.run_qc(progress=_progress(not args.quiet))
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(f"QC status: {report.status} — {len(report.errors)} error(s), {len(report.warnings)} warning(s)")
        for issue in report.issues:
            t = f" @ {issue.time:.2f}s" if issue.time is not None else ""
            print(f"  [{issue.severity}] {issue.code}{t}: {issue.message}")
    return 0 if not report.errors else 2


def cmd_export(args) -> int:
    mgr = _manager()
    mgr.open_project(args.project)
    if mgr.project.design is not None:
        proposed = sum(1 for c in mgr.project.design.clips if c.status == "proposed")
        if proposed:
            print(
                f"Warning: {proposed} proposed clip(s) are awaiting a Director-mode decision and will NOT be rendered. "
                "Run 'approve <project> --all' (or --approve IDS) first to include them."
            )
    options = ExportOptions(
        include_stems=not args.no_stems,
        include_assets=not args.no_assets,
        include_premiere_xml=not args.no_xml,
        include_zip=args.zip,
        run_qc=not args.no_qc,
        bit_depth=args.bit_depth,
    )
    manifest = mgr.export_package(args.out, options, progress=_progress(not args.quiet))
    print(f"Export package: {manifest.package_dir}")
    if manifest.zip_path:
        print(f"Zip archive: {manifest.zip_path}")
    print(f"Files: {len(manifest.files)} | QC: {(manifest.qc or {}).get('status', 'not run')} | final mix: {(manifest.loudness or {}).get('final_mix', {}).get('integrated_lufs')} LUFS")
    mgr.save_project()
    return 0


def cmd_pipeline(args) -> int:
    cfg = AppConfig.load()
    mgr = ProjectManager(cfg)
    out_dir = Path(args.out).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    mgr.new_project(args.name or Path(args.video).stem)
    info = mgr.import_video(args.video)
    print(f"[1/4] Video imported: {info.duration:.2f}s, {info.width}x{info.height} @ {info.fps:.2f} fps, audio={'yes' if info.has_audio else 'no'}")
    analysis = mgr.analyze_video(use_ai=not args.no_ai, progress=_progress(not args.quiet))
    print(f"[2/4] Analysis complete: {len(analysis.scenes)} scene(s), mode={analysis.provider_info.get('mode')}, transcript segments={len(analysis.transcript)}")
    design = mgr.generate_design(preset_id=args.preset, mode=args.mode, progress=_progress(not args.quiet))
    print(f"[3/4] Sound design generated: {len(design.clips)} clip(s) ({design.stats.get('music_clips')} music, {design.stats.get('sfx_clips')} sfx, {design.stats.get('ambient_clips')} ambient)")
    proposed = sum(1 for c in design.clips if c.status == "proposed")
    if args.mode == "director" and proposed and not args.approve_all:
        project_path = mgr.save_project(out_dir / f"{safe_filename(mgr.project.name, 'project')}.aadproj")
        print(f"      Director mode: {proposed} recommendation(s) are awaiting review — export skipped so nothing is rendered unapproved.")
        print(f"      Review/approve, then export:")
        print(f"        python -m app.cli approve \"{project_path}\" --all")
        print(f"        python -m app.cli export \"{project_path}\" --out \"{out_dir}\"")
        print("      (or re-run this pipeline with --approve-all to accept every recommendation automatically)")
        return 0
    if args.mode == "director" and proposed and args.approve_all:
        approved_count = mgr.approve_all_proposed()
        print(f"      --approve-all: approved {approved_count} proposed recommendation(s).")
    project_path = mgr.save_project(out_dir / f"{safe_filename(mgr.project.name, 'project')}.aadproj")
    options = ExportOptions(include_zip=args.zip)
    manifest = mgr.export_package(out_dir, options, progress=_progress(not args.quiet))
    print(f"[4/4] Export complete: {manifest.package_dir}")
    print(f"      QC status: {(manifest.qc or {}).get('status')} | final mix: {(manifest.loudness or {}).get('final_mix', {}).get('integrated_lufs')} LUFS / {(manifest.loudness or {}).get('final_mix', {}).get('true_peak_db')} dBTP")
    print(f"      Project file: {project_path}")
    return 0


# ---------------------------------------------------------------------------
# library
# ---------------------------------------------------------------------------

def _library() -> tuple[AppConfig, AudioLibrary]:
    cfg = AppConfig.load()
    cfg.ensure_dirs()
    return cfg, AudioLibrary(cfg.library_db, cfg)


def cmd_library_index(args) -> int:
    cfg, lib = _library()
    tags = [t.strip() for t in (args.tags or "").split(",") if t.strip()]
    try:
        result = lib.index_folder(
            args.folder, kind=args.kind, category=args.category or "", tags=tags,
            license=args.license or "", attribution=args.attribution or "",
            recursive=not args.no_recursive, loopable=args.loopable,
            analyze=not args.no_analyze, progress=_progress(not args.quiet),
        )
    except LibraryError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    print(f"Indexed {result['total']} file(s): added={result['added']} skipped={result['skipped']} errors={len(result['errors'])}")
    for err in result["errors"][:10]:
        print("  error:", err)
    print("Library:", lib.stats())
    return 0


def cmd_library_list(args) -> int:
    _, lib = _library()
    assets = lib.list_assets(kind=args.kind)
    if not assets:
        print("Library is empty for this kind.")
    for a in assets:
        print(f"{a.id}  {a.kind:7s} {a.category or '-':14s} mood={a.mood or '-':12s} {a.duration:6.1f}s bpm={a.bpm or '-':>6} energy={a.energy:.2f} lufs={a.loudness_lufs}  {a.name}")
    print(f"Total: {len(assets)}")
    return 0


def cmd_library_search(args) -> int:
    _, lib = _library()
    moods = [m.strip() for m in (args.moods or "").split(",") if m.strip()]
    hits = lib.search(
        kind=args.kind, query=" ".join(args.query), moods=moods, energy_target=args.energy, limit=args.limit,
    )
    if not hits:
        print("No matching assets. Index your own audio first (library-index).")
    for hit in hits:
        a = hit.asset
        print(f"{hit.score:5.2f}  {a.id}  {a.kind:7s} {a.category or '-':14s} {a.mood or '-':12s} {a.duration:6.1f}s  {a.name}")
    return 0


def cmd_library_set(args) -> int:
    _, lib = _library()
    changes = {}
    for field in ("name", "category", "mood", "license", "attribution", "energy", "loopable"):
        value = getattr(args, field, None)
        if value is not None:
            changes[field] = value
    if args.tags is not None:
        changes["tags"] = [t.strip() for t in args.tags.split(",") if t.strip()]
    asset = lib.update(args.asset_id, **changes)
    if asset is None:
        print("Asset not found.", file=sys.stderr)
        return 2
    print(f"Updated {asset.id}: kind={asset.kind} category={asset.category} mood={asset.mood} energy={asset.energy} loopable={asset.loopable} tags={asset.tags}")
    return 0


# ---------------------------------------------------------------------------
# presets
# ---------------------------------------------------------------------------

def cmd_presets(args) -> int:
    if args.what in ("design", "all"):
        print("Sound design presets (Auto / Director modes):")
        for pid, name in design_preset_names():
            print(f"  {pid:18s} {name}")
    if args.what in ("mastering", "all"):
        print("Mastering presets:")
        for pid, data in load_mastering_presets().items():
            print(f"  {pid:14s} {data.get('name')} — {data.get('target_lufs')} LUFS / {data.get('true_peak_db')} dBTP")
    if args.what in ("voice", "all"):
        print("Voice profiles:")
        for pid, data in load_voice_presets().items():
            print(f"  {pid:10s} {data.get('label', '')}")
    return 0


# ---------------------------------------------------------------------------
# parser
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ai-audio-director", description=f"{APP_NAME} v{__version__} headless CLI")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("doctor", help="Check FFmpeg, packages and AI provider status")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("analyze", help="Analyse a video (scenes, dialogue, emotion) and save a project")
    p.add_argument("video")
    p.add_argument("--project", default=None, help="Project file to write (*.aadproj)")
    p.add_argument("--no-ai", action="store_true", help="Disable AI providers (offline heuristics only)")
    p.add_argument("--quiet", action="store_true")
    p.set_defaults(func=cmd_analyze)

    p = sub.add_parser("design", help="Generate the sound design for an analysed project")
    p.add_argument("project")
    p.add_argument("--preset", default=None, choices=[pid for pid, _ in design_preset_names()])
    p.add_argument("--mode", default="auto", choices=["auto", "director"])
    p.add_argument("--no-ai", action="store_true", help="If analysis is missing, analyse with heuristics only")
    p.add_argument("--no-analyze", action="store_true", help="Do not auto-run analysis when missing")
    p.add_argument("--quiet", action="store_true")
    p.set_defaults(func=cmd_design)

    p = sub.add_parser("render", help="Render the final mastered mix to WAV")
    p.add_argument("project")
    p.add_argument("--out", required=True)
    p.add_argument("--bit-depth", type=int, default=None, choices=[16, 24, 32])
    p.add_argument("--quiet", action="store_true")
    p.set_defaults(func=cmd_render)

    p = sub.add_parser("qc", help="Run quality control checks")
    p.add_argument("project")
    p.add_argument("--json", action="store_true")
    p.add_argument("--no-render", action="store_true", help="Skip rendering audio for QC (structural checks only)")
    p.add_argument("--quiet", action="store_true")
    p.set_defaults(func=cmd_qc)

    p = sub.add_parser("approve", help="Approve or reject Director-mode recommendations")
    p.add_argument("project")
    p.add_argument("--all", action="store_true", help="Approve every proposed clip")
    p.add_argument("--approve", default=None, metavar="ID1,ID2", help="Comma-separated clip ids to approve")
    p.add_argument("--reject", default=None, metavar="ID3,ID4", help="Comma-separated clip ids to reject")
    p.set_defaults(func=cmd_approve)

    p = sub.add_parser("export", help="Export the Premiere-ready package")
    p.add_argument("project")
    p.add_argument("--out", required=True, help="Output folder")
    p.add_argument("--zip", action="store_true")
    p.add_argument("--no-stems", action="store_true")
    p.add_argument("--no-assets", action="store_true")
    p.add_argument("--no-xml", action="store_true")
    p.add_argument("--no-qc", action="store_true")
    p.add_argument("--bit-depth", type=int, default=None, choices=[16, 24, 32])
    p.add_argument("--quiet", action="store_true")
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("pipeline", help="One-shot: analyze → design → export")
    p.add_argument("video")
    p.add_argument("--out", required=True)
    p.add_argument("--preset", default=None, choices=[pid for pid, _ in design_preset_names()])
    p.add_argument("--mode", default="auto", choices=["auto", "director"])
    p.add_argument("--name", default=None)
    p.add_argument("--no-ai", action="store_true")
    p.add_argument("--approve-all", action="store_true", help="Director mode: accept every recommendation automatically before export")
    p.add_argument("--zip", action="store_true")
    p.add_argument("--quiet", action="store_true")
    p.set_defaults(func=cmd_pipeline)

    p = sub.add_parser("library-index", help="Index a folder of music / SFX / ambience into the library")
    p.add_argument("folder")
    p.add_argument("--kind", required=True, choices=["music", "sfx", "ambient"])
    p.add_argument("--category", default=None)
    p.add_argument("--tags", default=None, help="Comma separated extra tags")
    p.add_argument("--license", default=None)
    p.add_argument("--attribution", default=None)
    p.add_argument("--no-recursive", action="store_true")
    p.add_argument("--loopable", action="store_true", default=None)
    p.add_argument("--no-loopable", action="store_false", dest="loopable")
    p.add_argument("--no-analyze", action="store_true")
    p.add_argument("--quiet", action="store_true")
    p.set_defaults(func=cmd_library_index)

    p = sub.add_parser("library-list", help="List indexed assets")
    p.add_argument("--kind", choices=["music", "sfx", "ambient"], default=None)
    p.set_defaults(func=cmd_library_list)

    p = sub.add_parser("library-search", help="Search assets (lexical-semantic query)")
    p.add_argument("query", nargs="*")
    p.add_argument("--kind", choices=["music", "sfx", "ambient"], default=None)
    p.add_argument("--moods", default=None)
    p.add_argument("--energy", type=float, default=None)
    p.add_argument("--limit", type=int, default=15)
    p.set_defaults(func=cmd_library_search)

    p = sub.add_parser("library-set", help="Update metadata of an asset")
    p.add_argument("asset_id")
    p.add_argument("--name")
    p.add_argument("--category")
    p.add_argument("--mood")
    p.add_argument("--tags", default=None)
    p.add_argument("--energy", type=float)
    p.add_argument("--loopable", action="store_true", default=None)
    p.add_argument("--no-loopable", action="store_false", dest="loopable")
    p.add_argument("--license")
    p.add_argument("--attribution")
    p.set_defaults(func=cmd_library_set)

    p = sub.add_parser("presets", help="List presets")
    p.add_argument("--what", choices=["design", "mastering", "voice", "all"], default="all")
    p.set_defaults(func=cmd_presets)
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except (ProjectError, LibraryError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
