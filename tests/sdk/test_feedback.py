"""Focused execution propagates failure; reusable programs never share fixture state."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from harness.phases import Recorder
from sdk import feedback
from sdk.consumers.rust import rust_station_lifetime as rust


class Feedback(unittest.TestCase):
    def test_failed_focused_task_retains_original_failure_and_scope(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = root / 'just'
            script.write_text('#!/bin/sh\necho deliberate-failure\nexit 23\n')
            script.chmod(0o700)
            record = Recorder(root)
            with patch.dict(os.environ, {'PATH': str(root) + os.pathsep + os.environ['PATH']}), \
                    patch.object(feedback, 'ROOT', root), patch.object(feedback, 'recorder', return_value=record), \
                    patch('harness.phases.recorder', return_value=record):
                with self.assertRaises(subprocess.CalledProcessError) as failure:
                    feedback.execute('rust', 'full')
            self.assertEqual(failure.exception.returncode, 23)
            result = json.loads(next(record.directory.glob('sdk-feedback-*.json')).read_text())
            self.assertFalse(result['completed'])
            self.assertEqual((result['scope'], result['outcome']), ('full', 'failed'))
            self.assertIn('deliberate-failure', (record.directory / 'full.log').read_text())

    def test_rust_lifetime_builds_once_and_provisions_each_history(self):
        with tempfile.TemporaryDirectory() as directory:
            histories = []
            calls = []
            host = Path(directory) / 'installed-rust'
            def provision(node, caller, mode, *, station_case):
                self.assertEqual((node, caller, mode), ('node', 'caller', 'station-transaction'))
                with tempfile.TemporaryDirectory(dir=directory) as data:
                    profile = Path(data) / 'profile'
                    history = Path(f'{profile}.station-exception.binding')
                    history.write_bytes(b'original')
                    histories.append(history)
                    def restart():
                        calls.append('restart')
                    station_case(caller, profile, 'url', restart)
                    self.assertEqual(history.read_bytes(), b'original')

            def invoke(command, **kwargs):
                if command[0] == host:
                    seed, binding = command[2:]
                    self.assertEqual(seed.parent, histories[-1].parent)
                    self.assertEqual(seed.stat().st_mode & 0o777, 0o600)
                    self.assertEqual(binding, histories[-1])
                    calls.append('host')
                else:
                    calls.append(command[2])

            with patch.object(rust, 'install_rust', return_value=({}, host)) as build, \
                    patch.object(rust, 'reject_rust_consumer') as rejected, \
                    patch.object(rust, 'run', side_effect=provision), \
                    patch.object(rust.subprocess, 'run', side_effect=invoke):
                rust.exercise(3, 'node', 'caller', Path('packages'))
            build.assert_called_once()
            rejected.assert_called_once()
            self.assertEqual(len(set(histories)), 3)
            self.assertEqual(calls, ['station-transaction-setup-exception', 'host', 'restart',
                                     'station-transaction-recover-exception', 'station-transaction-verify-exception'] * 3)


if __name__ == '__main__':
    unittest.main()
