"""Replace installed application processes and verify their ordinary database state."""
import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile

from sdk.direct_sdk_catalog import install_beam, install_c, install_dotnet, install_java, install_node, install_python, install_ruby, install_rust
from sdk.paths import ROOT
from storage.tables.direct_table_service import run
from runtime.station.transactional import CapacityProxy


@dataclass
class Application:
    language: str
    command: list
    env: dict
    directory: Path

    def start(self, role, url, seed, binding, peer):
        if self.language in ('java', 'c', 'cpp'):
            args = [url, role, seed, binding, peer, '1']
            if self.language == 'java':
                args.append('30000')
        else:
            config = binding.with_suffix(binding.suffix + '.json')
            settings = dict(binding=json.loads(binding.read_bytes()), peer_binding=json.loads(peer.read_bytes()), url=url, seed_file=str(seed))
            if self.language in ('node', 'python'):
                settings['timeout_ms'] = 30000
            config.write_text(json.dumps(settings))
            args = [role, config] if self.language == 'python' else [config, role]
            args.extend(['--commits', '1'])
        return subprocess.Popen([*self.command, *args], env=self.env, cwd=self.directory, start_new_session=True)

    def consume(self, *args):
        with self.start(*args) as child:
            try:
                code = child.wait(timeout=180)
                if code:
                    raise subprocess.CalledProcessError(code, child.args)
            finally:
                if child.poll() is None:
                    os.killpg(child.pid, signal.SIGKILL)


def applications(language, packages, root):
    if language == 'java':
        env, java = install_java(packages, root, examples=True)
        commands = {language: [*java, 'io.transit.examples.CounterMain']}
    elif language == 'python':
        python, env, _ = install_python(packages, root, examples=True)
        commands = {language: [Path(python).parent / 'transit-python-counter']}
    elif language in ('erlang', 'elixir', 'beam'):
        env, _ = install_beam(packages, root, examples=True)
        commands = {
            'erlang': ['erl', '-noshell', '-eval', 'transit_erlang_counter:main(init:get_plain_arguments()),halt().', '-extra'],
            'elixir': ['elixir', '-e', 'Transit.SdkExamples.CounterMain.main(System.argv())', '--'],
        }
    elif language == 'ruby':
        env, _ = install_ruby(packages, root, examples=True)
        commands = {language: [root / 'gems/bin/transit-ruby-counter']}
    elif language == 'node':
        env, _ = install_node(packages, root, examples=True)
        commands = {language: [root / 'node_modules/.bin/transit-node-counter']}
    elif language == 'rust':
        env, app = install_rust(packages, root, examples=True)
        commands = {language: [app]}
    elif language == 'dotnet':
        env, app = install_dotnet(packages, root, examples=True)
        commands = {language: ['dotnet', app / 'Consumer.dll']}
    elif language in ('c/c++', 'c'):
        env, prefix = install_c(packages, root, examples=True)
        commands = {'c': [prefix / 'bin/transit-c-counter'], 'cpp': [prefix / 'bin/transit-cpp-counter']}
    else:
        raise ValueError(language)
    return {name: Application(name, command, env, root) for name, command in commands.items()}


def exercise(packages, caller, profile, url, restart, *, language):
    installed = applications(language, packages, profile.parent / 'installed-examples')
    first = 'c' if language == 'c/c++' else language
    other = {'c': 'cpp', 'erlang': 'elixir', 'elixir': 'erlang'}.get(first, first)
    schedule(caller, profile, url, restart, installed[first], installed[other], swap=True)


def schedule(caller, profile, url, restart, first, replacement, *, swap):
    vectors = json.loads((ROOT / 'tests/sdk/sdk-codecs-v1.json').read_bytes())['valid']
    maximum = 2**63 - 1
    minimum = -2**63
    amount = 2**53 + 1 if swap else 2**64 - 1

    def fixture(name):
        return Path(f'{profile}.example-{name}')

    def vector(variant, **fields):
        matches = [v for v in vectors if v['variant'] == variant and all(v.get(k) == arg for k, arg in fields.items())]
        assert len(matches) == 1, (variant, fields)
        return bytes.fromhex(matches[0]['hex'])

    fixture('add').write_bytes(vector('Add', value=str(amount)))
    fixture('start').write_bytes(next(bytes.fromhex(v['hex']) for v in vectors if v['variant'] == 'Start' and v['codec'] == 'counter'))
    fixture('insert').write_bytes(vector('Insert', key=str(maximum)))
    # Update the inserted key to SQL NULL using the published application format.
    fixture('update').write_bytes(vector('Update', key='0')[:5] + maximum.to_bytes(8, 'little', signed=True) + bytes([0]))
    fixture('delete').write_bytes(vector('Delete', key=str(maximum)))
    for name, byte in (('service', '7a'), ('requester', '1d')):
        with fixture(name + '.seed').open('x') as out:
            os.fchmod(out.fileno(), 0o600)
            out.write(byte * 32)

    def phase(name):
        subprocess.run([caller, url, 'station-transaction-examples-' + name, profile], check=True, timeout=180)

    phase('setup')
    original = {role: fixture(role).read_bytes() for role in ('service', 'requester', 'table')}

    def consume(host, role):
        peer = {'requester': 'service', 'service': 'requester', 'table': 'table'}[role]
        seed = fixture('service.seed' if role == 'service' else 'requester.seed')
        host.consume(role, url, seed, fixture(role), fixture(peer))

    # Hold the signed reply after the authority accepts it and kill the entire
    # installed caller (including a language port) before it can observe it.
    service = json.loads(original['service'])
    control = int(service['actor']['control']['object']['object'])
    service_args = (fixture('service.seed'), fixture('service'), fixture('requester'))
    original_decision = {}

    def read_reply(action, result):
        get = action.get('kv', {}).get('get')
        return bool(get and int(get['object']['object']) == control and 'value' in result['kv'])

    def commit_reply(action, result):
        settling = action.get('transaction', {}).get('settle')
        if not settling or settling['command'] != 'commit':
            return False
        decision = result['transaction']['status']['observation'].get('decided')
        if not decision or decision['outcome'] != 'committed':
            return False
        original_decision.update(key=settling['key'], operation=settling['operation'], decision=decision)
        return True

    def validated(check):
        def inspect(envelope, response):
            action = envelope.get('action')
            if isinstance(action, dict):
                return check(action, response['result'])
            return False
        return inspect

    def lose_reply(host, check):
        with CapacityProxy(url, hold_direct=validated(check)) as proxy:
            with host.start('service', proxy.url, *service_args) as child:
                try:
                    assert proxy.stopped.wait(timeout=90), 'Missing accepted signed reply'
                    assert child.poll() is None
                finally:
                    if child.poll() is None:
                        os.killpg(child.pid, signal.SIGKILL)
                    child.wait(timeout=15)
            assert child.returncode == -signal.SIGKILL
        restart()

    lose_reply(first, read_reply)
    lose_reply(first, commit_reply)
    recovered = []

    def recovery_reply(action, result):
        request = action.get('transaction', {}).get('recover')
        if request:
            assert request['key'] == original_decision['key']
            assert request['work']['settle']['operation'] == original_decision['operation']
            observed = result['transaction']['recovered']['status']['observation']['decided']
            assert observed == original_decision['decision']
            recovered.append(observed)
        return False

    with CapacityProxy(url, hold_direct=validated(recovery_reply)) as proxy:
        replacement.consume('service', proxy.url, *service_args)
    assert recovered, 'Replacement did not recover its original committed transaction'
    consume(replacement, 'requester')
    restart()
    consume(replacement if swap else first, 'service')
    restart()
    consume(first if swap else replacement, 'requester')
    total = vector('U64', value=str(amount)).hex()
    request = None

    def observe(table_turns, rows):
        nonlocal request
        phase('observe')
        state = json.loads(fixture('observation').read_bytes())
        assert state['completed'] == [2, 2, table_turns] and state['rows'] == rows, state
        assert state['total'] == total and state['observed'] == total, state
        saved = bytes.fromhex(state['request'])
        assert len(saved) == 12 and saved[:4] == b'TSU\x01' and int.from_bytes(saved[4:], 'little') != 0
        if request is not None:
            assert request == saved
        request = saved

    observe(0, [])
    consume(first, 'table')
    restart()
    observe(1, [dict(id=maximum, value=minimum)])
    consume(replacement, 'table')
    restart()
    observe(2, [dict(id=maximum, value=None)])
    consume(first, 'table')
    restart()
    observe(3, [])
    assert all(fixture(role).read_bytes() == saved for role, saved in original.items())
    print(f'Installed {first.language}/{replacement.language} examples completed 7 signed turns across replacements.', flush=True)
    return {'service': first.language, 'requester': replacement.language, 'turns': 7, 'total': str(amount), 'lost_read_reply': True, 'recovered_commit': True}


def ring(node, caller, packages):
    from harness.phases import phase
    with tempfile.TemporaryDirectory(prefix='transit-installed-station-ring-') as directory:
        hosts = {}
        for family in ('python', 'node', 'rust', 'ruby', 'c', 'java', 'dotnet', 'beam'):
            with phase('consumer-install', 'station-ring-' + family):
                hosts.update(applications(family, packages / ('wheels' if family == 'python' else family), Path(directory) / family))
        languages = ('python', 'c', 'java', 'erlang', 'node', 'cpp', 'elixir', 'dotnet', 'ruby', 'rust')
        assert set(hosts) == set(languages)
        observed = []
        for i, name in enumerate(languages):
            service, requester = hosts[name], hosts[languages[(i + 1) % len(languages)]]
            def pair(*fixture):
                observed.append(schedule(*fixture, service, requester, swap=False))
            with phase('scenario', f'station-ring-{service.language}-{requester.language}'):
                run(node, caller, 'station-transaction', station_case=pair)
        assert len(observed) == len(hosts)
        assert {v['service'] for v in observed} == {v['requester'] for v in observed} == set(hosts)
        from sdk.sdk_scenarios import check
        check('public-language-ring', {
            'pairs': [v['service'] + ' -> ' + v['requester'] for v in observed],
            'totals': sorted(set(v['total'] for v in observed)),
            'completed_turns': sum(v['turns'] for v in observed),
            'lost_read_replies': sum(v['lost_read_reply'] for v in observed),
            'recovered_commits': sum(v['recovered_commit'] for v in observed),
        })
        print(json.dumps({'pairs': observed}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('node', type=Path)
    parser.add_argument('caller', type=Path)
    parser.add_argument('packages', type=Path)
    parser.add_argument('--language', choices=('c/c++','java','python','ruby','node','rust','dotnet','erlang','elixir'), default='c/c++')
    parser.add_argument('--ring', action='store_true')
    args = parser.parse_args()
    node, caller, packages = (str(args.node.resolve(strict=True)), str(args.caller.resolve(strict=True)), args.packages.resolve(strict=True))
    if args.ring:
        ring(node, caller, packages)
    else:
        run(node, caller, 'station-transaction', station_case=lambda *fixture: exercise(packages, *fixture, language=args.language))
