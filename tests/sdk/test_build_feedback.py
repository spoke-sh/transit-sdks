"""Exercise the four benchmark cases and retain failed evidence across both Git roots."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from runner import build_feedback


def commit_source(root, path):
    source = root / path
    source.parent.mkdir(parents=True)
    source.write_text("// original\n")
    (root / ".gitignore").write_text(".cache/\nupstream/\n")
    subprocess.run(["git", "init", "-q", root], check=True)
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                    "commit", "-qm", "seed source"], cwd=root, check=True)


class BuildFeedback(unittest.TestCase):
    def test_independent_edits_and_failed_prefix(self):
        for fail in (False, True):
            with self.subTest(fail=fail), tempfile.TemporaryDirectory() as directory:
                base = Path(directory)
                source = base / "sdk"
                commit_source(source, "sdks/rust/transit-client/src/lib.rs")
                commit_source(source / "upstream", "packages/zig/transit-client/src/root.zig")
                nix = base / "nix"
                nix.write_text(f"#!{sys.executable}\n" + """
import os, subprocess, sys
from pathlib import Path
assert 'ZIG_LOCAL_PKG_DIR=zig-pkg' in sys.argv
if 'tasks/prepare.py' in sys.argv:
    subprocess.run(['git', 'clone', '-q', sys.argv[-1], 'upstream'], check=True)
    assert subprocess.check_output(['git', '-C', 'upstream', 'rev-parse', 'HEAD'], text=True).strip() == os.environ['SDK_TRANSIT_REVISION']
elif 'bindings::feedback' in sys.argv:
    marker = Path('.cache/count')
    marker.parent.mkdir(exist_ok=True)
    count = int(marker.read_text()) + 1 if marker.exists() else 1
    marker.write_text(str(count))
    sdk = 'mutation' in Path('sdks/rust/transit-client/src/lib.rs').read_text()
    native = 'mutation' in Path('upstream/packages/zig/transit-client/src/root.zig').read_text()
    assert (sdk, native) == [(False, False), (False, False), (True, False), (False, True)][count - 1]
    if os.environ['FAIL_WARM'] == 'True' and count == 2:
        sys.exit(23)
""")
                nix.chmod(0o700)
                env = {"PATH": str(base) + os.pathsep + os.environ["PATH"], "FAIL_WARM": str(fail)}
                with patch.dict(os.environ, env), patch.object(build_feedback, "ROOT", source), \
                        patch.object(sys, "argv", ["benchmark", "--work-root", directory]):
                    if fail:
                        with self.assertRaises(subprocess.CalledProcessError):
                            build_feedback.main()
                    else:
                        build_feedback.main()
                report = json.loads(next(source.glob(".cache/build-feedback/*/report.json")).read_text())
                self.assertEqual(report["completed"], not fail)
                self.assertEqual(len(report["cases"]), 2 if fail else 4)
                self.assertEqual(Path(report["work_directory"]).exists(), fail)
                if fail:
                    self.assertEqual(report["cases"][-1]["exit_code"], 23)
                    self.assertFalse(report["cases"][-1]["warm_target_met"])


if __name__ == "__main__":
    unittest.main()
