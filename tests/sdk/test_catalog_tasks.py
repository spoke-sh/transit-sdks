"""Verify the installed catalog schedules execute through each language recipe."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from sdk.catalog_check import validate_catalog_tasks
from sdk.paths import ROOT
from runner.task_coverage import read_recipes


class CatalogTasks(unittest.TestCase):
    def test_real_recipe_edit_cannot_hide_behind_metadata(self):
        with tempfile.TemporaryDirectory(prefix="transit-task-coverage-") as directory:
            root = Path(directory)
            shutil.copyfile(ROOT / "justfile", root / "justfile")
            shutil.copytree(ROOT / "tasks", root / "tasks")
            path = root / "tasks/bindings.just"
            original = path.read_text()
            call = "    just bindings::direct-catalog-python\n"
            self.assertEqual(original.count(call), 1)
            for replacement in (
                "", "    # just bindings::direct-catalog-python\n",
                "    echo just bindings::direct-catalog-python\n",
                "    just bindings::direct-catalog-python || true\n", call + call,
            ):
                with self.subTest(replacement=replacement):
                    path.write_text(original.replace(call, replacement))
                    with self.assertRaisesRegex(AssertionError, "python-test must invoke"):
                        validate_catalog_tasks(read_recipes(root))
            # The focused aggregate must keep the same eight schedules too.
            path.write_text(original.replace(
                "authorization: direct-catalog-python ", "authorization: "))
            with self.assertRaisesRegex(AssertionError, "authorization must invoke"):
                validate_catalog_tasks(read_recipes(root))
            path.write_text("this is not valid Just syntax\n")
            with self.assertRaises(subprocess.CalledProcessError):
                read_recipes(root)


if __name__ == "__main__":
    unittest.main()
