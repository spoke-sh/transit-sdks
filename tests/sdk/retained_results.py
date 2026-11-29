"""Alternate independent installed signers and readers on a service-managed finite SELECT."""
import base64
import json
from pathlib import Path
import shutil
import subprocess
import sys
from sdk.direct_sdk_catalog import install_node, install_python, install_rust
from sdk.paths import ROOT
from storage.tables.direct_table_service import run


def exercise(packages, endpoint, profile, seed):
    programs = []
    for language, installer, source in [('python', install_python, 'retained_requester.py'),
                                        ('node', install_node, 'retained_requester.mjs')]:
        target = profile.parent / ('requester-' + language)
        if language == 'node':
            env, _ = installer(packages / 'node', target)
            command = ['node']
        else:
            python, env, _ = installer(packages / 'wheels', target)
            command = [python, '-IB']
        shutil.copy2(ROOT / 'tests/sdk/consumers' / language / source, target / source)
        programs.append(([*command, source], env, target))

    rust = profile.parent / 'requester-rust'
    env, binary = install_rust(packages / 'rust', rust, 'retained_requester.rs')
    programs.append(([binary], env, rust))

    def invoke(program, **operation):
        command, env, cwd = programs[program]
        output = subprocess.check_output(command, cwd=cwd, env=env, timeout=90,
                                         input=json.dumps(dict(operation, config=config)).encode())
        reply = json.loads(output)
        if 'arrowHex' in reply:
            reply['arrow'] = base64.b64encode(bytes.fromhex(reply.pop('arrowHex'))).decode()
        return reply

    for scenario, count, pages in [('original', 41, 6), ('queued', 2, 3)]:
        ref = json.loads(Path(f'{profile}.result-{scenario}').read_bytes())
        config = dict(connection=ref['connection'], seed=str(seed), url=endpoint,
                      result=Path(f'{profile}.result-url').read_text())
        cursor, rows = None, 0
        for index in range(pages):
            signed = invoke(index % len(programs), action='read', reference=ref, cursor=cursor)
            page = invoke((index + 1) % len(programs), **signed)
            arrow = base64.b64decode(page['arrow'], validate=True)
            if scenario == 'original':
                assert arrow == Path(f'{profile}.retained-{index}.arrow').read_bytes()
                assert page['count'] == min(count - rows, 8)
            else:
                assert arrow and page['count'] == min(count - rows, 1)
            rows += page['count']
            cursor = page['cursor']
            assert int(cursor['rows']) == rows and int(cursor['index']) == index + 1
            assert cursor['done'] == (index + 1 == pages)
            assert page['total'] == (str(count) if cursor['done'] else None)
        assert rows == count
        repeat = invoke(0, **invoke(1, action='read', reference=ref, cursor=cursor))
        assert repeat == dict(arrow='', count=0, total=str(count), cursor=cursor)
        cancel = invoke(0, action='cancel', reference=ref)
        assert all(invoke(i, **cancel) == dict(phase='complete') for i in range(len(programs)))
    print('Installed Python, Node and Rust exchanged signed requests, exact Arrow pages, terminal cursors and original cancellation decisions.')


if __name__ == '__main__':
    node, caller, query_host, server, packages = [Path(path).resolve(strict=True) for path in sys.argv[1:]]
    run(node, caller, 'retained-host', str(query_host), str(server),
        retained_consumer=lambda *args: exercise(packages, *args))
