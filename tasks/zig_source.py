"""Stage the public Zig facade with its exact runtime source dependencies."""
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def stage_sources(stage, identity=None):
    runtime = ROOT / "upstream"
    inputs = [
        (ROOT, stage, ("sdks/zig", "VERSION", "LICENSE", "flake.lock")),
        (runtime, stage / "upstream", ("packages/zig", "third_party")),
        (runtime, stage, ("examples/work-items",)),
        (ROOT, stage, ("examples/work-items/build.zig", "examples/work-items/build.zig.zon")),
    ]
    for source, directory, paths in inputs:
        files = subprocess.check_output(["git", "ls-files", "-z", "--", *paths], cwd=source)
        for name in files.decode().split("\0"):
            if source == runtime and name in ("examples/work-items/build.zig", "examples/work-items/build.zig.zon"):
                continue
            if not name:
                continue
            destination = directory / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source / name, destination)
            if identity and name == "VERSION":
                destination.write_text(identity["release"] + "\n")
            elif identity and destination.name == "build.zig.zon" and not name.startswith("third_party/"):
                original = '.version = "' + identity["base_version"] + '"'
                version = '.version = "' + identity["package_versions"]["zig"] + '"'
                destination.write_text(destination.read_text().replace(original, version))
