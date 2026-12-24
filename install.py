"""Copy a self-contained skill to an explicit project. Never overwrite."""

import argparse
import shutil
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("project", type=Path)
parser.add_argument("--host", choices=["all", "claude", "codex", "antigravity"], default="all")
args = parser.parse_args()
root = args.project.resolve(strict=True)
source = Path(__file__).resolve().parent / "src/model-orchestrator"
folders = (
    ["agents", "claude"]
    if args.host == "all"
    else ["claude" if args.host == "claude" else "agents"]
)
targets = [root / ("." + name) / "skills" / source.name for name in folders]
for target in targets:
    if target.exists() or target.is_symlink() or target.resolve() != target:
        parser.error(f"Refusing existing or symlinked destination {target}")
for target in targets:
    shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    if ".claude" in target.parts:
        shutil.rmtree(target / "agents")
        manifest = target / "SKILL.md"
        manifest.write_text(
            manifest.read_text().replace("---\n", "---\nargument-hint: '[task or status]'\n", 1)
        )
    print(target)
