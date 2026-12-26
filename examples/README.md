# examples/

This folder is for example projects and sample exports. Media files, project
files (`*.aadproj`) and rendered packages are **not** committed (see
`.gitignore`) to keep the repository free of footage, licensed music and large
binaries.

Generate your own example in a few seconds:

```bash
# 1) Procedural CC0 demo sound library (music / SFX / ambience) + local index
python scripts/generate_demo_assets.py --out demo_library --index

# 2) Synthetic 3-scene demo video (green forest / grey city / bright office)
python scripts/generate_demo_video.py --out demo.mp4

# 3) One-shot pipeline: analyze -> design -> export Premiere package (+zip)
python -m app.cli pipeline demo.mp4 --out exports --preset cinematic --zip

# 4) Inspect the result
ls exports/demo_Premiere_Package
cat exports/demo_Premiere_Package/Reports/sound_design_report.md
```

Open the saved project in the desktop app:

```bash
python -m app.main exports/demo.aadproj
```
