r"""
Builds ImageOverlay.exe with all your current images baked in.

Put this file next to overlay.py and overlay_config.json, then run:
    python build.py
Result: dist\ImageOverlay.exe  (needs internet once, to install PyInstaller)
"""
import json
import os
import shutil
import subprocess
import sys

here = os.path.dirname(os.path.abspath(__file__))
config_path = os.path.join(here, "overlay_config.json")

if not os.path.isfile(config_path):
    sys.exit("overlay_config.json not found next to build.py - run overlay.py and add your images first.")

with open(config_path, "r", encoding="utf-8") as f:
    cfg = json.load(f)

stage = os.path.join(here, "build_stage")
bundle = os.path.join(stage, "bundled")
shutil.rmtree(stage, ignore_errors=True)
os.makedirs(bundle)

manifest = {"opacity": cfg.get("opacity", 0.6), "size": cfg.get("size", 300), "images": []}
if cfg.get("hotkeys"):  # your hotkeys become the exe's starting ones
    manifest["hotkeys"] = cfg["hotkeys"]
for n, item in enumerate(cfg.get("images", []), 1):
    src = item["path"]
    if not os.path.isfile(src):
        print(f"Skipped (missing): {src}")
        continue
    fname = f"{n:02d}{os.path.splitext(src)[1].lower()}"
    shutil.copy2(src, os.path.join(bundle, fname))
    manifest["images"].append({"file": fname, "name": item["name"]})

if not manifest["images"]:
    sys.exit("No images found in overlay_config.json - nothing to bundle.")

with open(os.path.join(bundle, "manifest.json"), "w", encoding="utf-8") as f:
    json.dump(manifest, f, indent=2)
print(f"Bundling {len(manifest['images'])} image(s)...")

subprocess.check_call([sys.executable, "-m", "pip", "install", "--upgrade", "pyinstaller", "pillow"])
subprocess.check_call([
    sys.executable, "-m", "PyInstaller", "--onefile", "--noconsole", "--clean",
    "--name", "ImageOverlay",
    "--add-data", f"{bundle}{os.pathsep}bundled",
    "--distpath", os.path.join(here, "dist"),
    "--workpath", os.path.join(stage, "work"),
    "--specpath", stage,
    os.path.join(here, "overlay.py"),
])
print("\nDone! Your app: " + os.path.join(here, "dist", "ImageOverlay.exe"))
