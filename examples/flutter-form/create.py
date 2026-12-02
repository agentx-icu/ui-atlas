"""Create the independent sample in a caller-selected empty directory."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
workspace = Path(sys.argv[1]).resolve()
workspace.mkdir(parents=True)
app = workspace / "sample"
subprocess.run(["flutter", "create", "--no-pub", "--platforms=macos", "--project-name=atlas_form",
                "--org=org.uiatlas.example", str(app)], check=True)
(app / "test" / "widget_test.dart").unlink(missing_ok=True)
pubspec = app / "pubspec.yaml"
pubspec.write_text(pubspec.read_text().replace("dev_dependencies:", "dev_dependencies:\n  integration_test:\n    sdk: flutter"))
for source, target in {"main.dart": "lib/main.dart", "atlas_test.dart": "integration_test/atlas_test.dart",
                       "driver.dart": "test_driver/driver.dart"}.items():
    dest = app / target
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(here / "app_files" / source, dest)
subprocess.run(["flutter", "pub", "get"], cwd=app, check=True)
git = ["git", "-C", str(app)]
subprocess.run([*git, "init", "-b", "main"], check=True)
subprocess.run([*git, "add", "."], check=True)
subprocess.run([*git, "-c", "user.name=UI Atlas Example", "-c", "user.email=ui-atlas@example.invalid",
                "commit", "-m", "Add independent Flutter form example"], check=True, stdout=subprocess.DEVNULL)
subprocess.run([*git, "remote", "add", "origin", str(app)], check=True)
shutil.copytree(here / "adapter", workspace / "adapter")
(workspace / "ui-atlas.json").write_text(json.dumps({"apps": {"sample": {"path": "sample", "adapter": "adapter"}}}))
