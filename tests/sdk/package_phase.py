"""Record a language packaging command against the SDK checkout."""
import subprocess
import sys

from harness.phases import Recorder
from runner.capture import run
from sdk.paths import ROOT

if __name__ == "__main__":
    language, *command = sys.argv[1:]
    recorder = Recorder(ROOT)
    with recorder.phase("packaging", language) as result:
        try:
            run(command, cwd=ROOT, log=recorder.directory / "command.log", result=result).check_returncode()
        except subprocess.CalledProcessError as error:
            raise SystemExit(error.returncode if error.returncode > 0 else 128 - error.returncode)
