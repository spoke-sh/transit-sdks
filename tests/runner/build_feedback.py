"""Measure clean, warm, SDK-edit and shared-native-edit Rust feedback in an isolated checkout."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from runner.capture import provenance, run, write_json

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work-root', type=Path, default=Path('/var/tmp'))
    args = parser.parse_args()
    assert not subprocess.check_output(['git', 'status', '--porcelain'], cwd=ROOT), 'Benchmark requires committed source'
    identity = provenance(ROOT)
    runtime = provenance(ROOT / 'upstream')
    assert not runtime['dirty'], 'Benchmark requires clean prepared Transit inputs'
    root = Path(tempfile.mkdtemp(prefix='transit-build-feedback-', dir=args.work_root))
    checkout, scratch = root / 'src', root / 'tmp'
    scratch.mkdir()
    destination = ROOT / '.cache/build-feedback' / root.name
    destination.mkdir(parents=True)
    report = dict(version=1, **identity, transit=runtime, cases=[], completed=False,
                  cache_condition='Fresh checkout and Zig caches; pinned Nix binary substitutes remain available',
                  work_directory=str(root), local_sdk_warm_target_seconds=180)
    def checkpoint():
        write_json(destination / 'report.json', report)
    checkpoint()
    try:
        subprocess.run(['git', 'clone', '--quiet', '--local', '--no-hardlinks', str(ROOT), str(checkout)], check=True)
        subprocess.run(['git', 'checkout', '--quiet', '--detach', identity['revision']], cwd=checkout, check=True)
        environment = {key: value for key, value in os.environ.items()
                       if not key.startswith('TRANSIT_') and key not in {'CI_NATIVE_BUNDLE_DIR', 'CI_FEEDBACK_TASK', 'ZIG_GLOBAL_CACHE_DIR', 'ZIG_LOCAL_PKG_DIR'}}
        environment["SDK_TRANSIT_REVISION"] = runtime["revision"]
        shell = ['nix', 'develop', '.#ci-bindings', '--command', 'env', f'TMPDIR={scratch}',
                 f'ZIG_GLOBAL_CACHE_DIR={root / "zig"}', 'ZIG_LOCAL_PKG_DIR=zig-pkg']
        preparation = {}
        run([*shell, 'python3', '-B', 'tasks/prepare.py', '--source', str(ROOT / 'upstream')], cwd=checkout, env=environment,
            log=destination / 'prepare.log', result=preparation).check_returncode()
        report['preparation'] = preparation
        run([*shell, 'vp', 'install', '--frozen-lockfile'], cwd=checkout, env=environment,
            log=destination / 'dependencies.log', result=report.setdefault('dependencies', {})).check_returncode()
        edits = {'sdk-edit': 'sdks/rust/transit-client/src/lib.rs',
                 'shared-native-edit': 'upstream/packages/zig/transit-client/src/root.zig'}
        for name in ('clean', 'warm-noop', 'sdk-edit', 'shared-native-edit'):
            # Independent edit cases share only compilation caches. Restore source
            # from the exact benchmark commit before applying the next mutation.
            subprocess.run(['git', 'reset', '--quiet', '--hard', identity['revision']], cwd=checkout, check=True)
            subprocess.run(['git', 'restore', '--worktree', '.'], cwd=checkout / 'upstream', check=True)
            if name in edits:
                path = checkout / edits[name]
                with path.open('a') as output:
                    output.write('\n// Isolated build-feedback input mutation.\n')
            entry = dict(case=name, **provenance(checkout), transit=provenance(checkout / 'upstream'), source_edit=edits.get(name), completed=False)
            report['cases'].append(entry)
            checkpoint()
            owners = (checkout, checkout / 'upstream')
            before = {owner: set((owner / '.cache/checks/phases').glob('*/*.json')) for owner in owners}
            started = time.monotonic()
            try:
                run([*shell, 'just', 'bindings::feedback', 'rust'], cwd=checkout, env=environment,
                    log=destination / f'{name}.log', result=entry).check_returncode()
            finally:
                entry['seconds'] = round(time.monotonic() - started, 3)
                entry['warm_target_met'] = entry['completed'] and entry['exit_code'] == 0 and name != 'clean' and entry['seconds'] <= 180
                phases = destination / 'phases' / name
                for owner, previous in before.items():
                    for source in set((owner / '.cache/checks/phases').glob('*/*.json')) - previous:
                        target = phases / ('transit' if owner != checkout else 'sdks') / source.parent.name / source.name
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(source, target)
                checkpoint()
        report['completed'] = True
    finally:
        checkpoint()
        print(f'Build feedback evidence: {destination / "report.json"}', flush=True)
        if summary := os.getenv('GITHUB_STEP_SUMMARY'):
            with open(summary, 'a') as output:
                output.write('\n### Rust build feedback experiments\n\n| Case | Seconds | Passed | Warm target |\n| --- | ---: | --- | --- |\n')
                for entry in report['cases']:
                    output.write(f"| {entry['case']} | {entry.get('seconds')} | {entry['completed'] and entry.get('exit_code') == 0} | {entry.get('warm_target_met')} |\n")
        if report['completed']:
            shutil.rmtree(root)
        else:
            print(f'Incomplete benchmark; private checkout retained: {root}', flush=True)


if __name__ == '__main__':
    main()
