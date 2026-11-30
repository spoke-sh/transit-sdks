"""Alternate independent installed signers and readers on a service-managed finite SELECT."""
import base64
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time
from query.arrow.fuze_logical_arrow import arrow_cell, read_stream
from sdk.direct_sdk_catalog import c_application, install_c, install_beam, install_dotnet, install_java, install_node, install_python, install_ruby, install_rust
from sdk.paths import ROOT
from sdk.sdk_scenarios import check
from storage.tables.direct_table_service import run


def exercise(packages, endpoint, profile, seed):
    programs = []
    for language, installer, source in [('python', install_python, 'retained_requester.py'),
                                        ('node', install_node, 'retained_requester.mjs'),
                                        ('ruby', install_ruby, 'retained_requester.rb')]:
        target = profile.parent / ('requester-' + language)
        if language in ('node', 'ruby'):
            env, _ = installer(packages / language, target)
            command = [language]
        else:
            python, env, _ = installer(packages / 'wheels', target)
            command = [python, '-IB']
        shutil.copy2(ROOT / 'tests/sdk/consumers' / language / source, target / source)
        programs.append(([*command, source], env, target))

    rust = profile.parent / 'requester-rust'
    env, binary = install_rust(packages / 'rust', rust, 'retained_requester.rs')
    programs.append(([binary], env, rust))

    java = profile.parent / 'requester-java'
    env, command = install_java(packages / 'java', java, ('RetainedRequester.java',))
    programs.append(([*command, 'RetainedRequester'], env, java))

    dotnet = profile.parent / 'requester-dotnet'
    env, app = install_dotnet(packages / 'dotnet', dotnet, ('RetainedRequester.cs',))
    programs.append((['dotnet', app / 'Consumer.dll'], env, dotnet))

    beam = profile.parent / 'requester-beam'
    env, classes = install_beam(packages / 'beam', beam, ('retained_requester.erl',), ('retained_adapter.ex',))
    programs.extend([(['erl', '-noshell', '-pa', classes, '-eval', 'retained_requester:main(transit_retained),halt().'], env, beam),
                     (['elixir', '-pa', classes, '-e', ':retained_requester.main(RetainedAdapter)'], env, beam)])

    native = profile.parent / 'requester-c'
    packages_env = install_c(packages / 'c', native)
    for header in ('catalog_sdk_io.h','consumers/retained_io.h'):
        shutil.copy2(ROOT / 'tests/sdk' / header, native)
    for language, extension in [('c','c'),('cpp','cpp')]:
        binary = c_application(native, packages_env, language, 'retained_requester.' + extension)
        programs.append(([binary.rename(native / language)], packages_env[0], native))

    def invoke(program, **operation):
        command, env, cwd = programs[program]
        if cwd == native:
            connection = config['connection']
            scope = connection['scope']
            action = operation.get('action', 'send')
            args = [action, config['url'], config['result'], config['seed'], scope['realm'], connection['principal'],
                    scope['resource'], scope['catalog'], connection['audience'], connection['branch'],
                    '-' if connection['role'] is None else connection['role']]
            if action == 'prepare_select':
                (cwd / 'queue').write_text(json.dumps(operation['queue']))
                (cwd / 'source').write_text(json.dumps(operation['source']))
                (cwd / 'input').write_text(operation['sql'])
                args.extend(operation['operations'].get(key, '0') for key in ('job', 'pin', 'release', 'append'))
                assert operation['parameters'] in ([], [True])
                args.append(len(operation['parameters']))
            elif action == 'publish_select':
                (cwd / 'input').write_text(operation['saved'])
            elif action == 'send':
                (cwd / 'input').write_text(operation['signed'])
            else:
                ref = operation['reference']
                (cwd / 'input').write_text(json.dumps(ref['slot']))
                args.extend(ref['authority'][key] for key in ('database','schema','table'))
                if cursor := operation.get('cursor'):
                    args.extend([cursor['index'],cursor['rows'],int(cursor['done']),cursor['previous'],cursor['basis'],cursor['schema']])
                if action in ('read', 'status') and ref.get('secondary'):
                    args.extend(ref['secondary'][key] for key in ('database','schema','table'))
                args.append(ref.get('kind', 'table'))
            output = subprocess.check_output([*command,*map(str,args)],cwd=cwd,env=env,timeout=90)
            if action in ('read', 'status', 'cancel'):
                return dict(signed=output.decode())
        else:
            output = subprocess.check_output(command, cwd=cwd, env=env, timeout=90,
                                             input=json.dumps(dict(operation, config=config)).encode())
        reply = json.loads(output)
        if 'savedHex' in reply:
            reply['saved'] = bytes.fromhex(reply.pop('savedHex')).decode()
        if 'arrowHex' in reply:
            reply['arrow'] = base64.b64encode(bytes.fromhex(reply.pop('arrowHex'))).decode()
        return reply

    decoded = []
    terminal_reopens = 0
    cancellations = 0
    for scenario, count, pages in [('original', 41, 6), ('queued', 2, 3), ('joined', 1, 2)]:
        ref = json.loads(Path(f'{profile}.result-{scenario}').read_bytes())
        config = dict(connection=ref['connection'], seed=str(seed), url=endpoint,
                      result=Path(f'{profile}.result-url').read_text())
        commitments = None
        # Every installed signer and foreign reader handles each result shape.
        for rotation in range(len(programs) if scenario in ('original', 'joined') else 1):
            cursor, rows = None, 0
            for index in range(pages):
                signer = (index + rotation) % len(programs)
                signed = invoke(signer, action='read', reference=ref, cursor=cursor)
                page = invoke((signer + 1) % len(programs), **signed)
                members = page['commitments']
                if scenario == 'joined':
                    assert len(members) == 2 and members[0] != members[1]
                    assert all(len(bytes.fromhex(member)) == 32 for member in members)
                else:
                    assert members == []
                if commitments is None:
                    commitments = members
                assert members == commitments
                arrow = base64.b64decode(page['arrow'], validate=True)
                if scenario == 'original':
                    assert arrow == Path(f'{profile}.retained-{index}.arrow').read_bytes()
                    assert page['count'] == min(count - rows, 8)
                else:
                    assert arrow and page['count'] == min(count - rows, 1)
                    if scenario == 'joined' and index == 0:
                        assert arrow == Path(f'{profile}.joined.arrow').read_bytes()
                rows += page['count']
                cursor = page['cursor']
                assert int(cursor['rows']) == rows and int(cursor['index']) == index + 1
                assert cursor['done'] == (index + 1 == pages)
                assert page['total'] == (str(count) if cursor['done'] else None)
            assert rows == count
            decoded.append((scenario, rows, pages))
        for i in range(len(programs)):
            repeat = invoke((i + 1) % len(programs), **invoke(i, action='read', reference=ref, cursor=cursor))
            assert invoke((i + 1) % len(programs), **invoke(i, action='status', reference=ref)) == dict(phase='complete')
            assert repeat == dict(commitments=commitments, arrow='', count=0, total=str(count), cursor=cursor)
            terminal_reopens += 1
        cancel = invoke(0, action='cancel', reference=ref)
        for index in range(len(programs)):
            assert invoke(index, **cancel) == dict(phase='complete')
            cancellations += 1
    declarations = json.loads(Path(f'{profile}.select-declarations').read_bytes())
    profiles = (
        ('document_revision', 'document', 'SELECT count(*) FROM expanded_notes WHERE enabled = $1', [True], 2),
        ('table', 'table', 'SELECT count(*) FROM samples WHERE id = 1', [], 1),
        ('kv_prefix', 'kv', 'SELECT count(*) FROM entries', [], 3),
    )
    publishers = tuple(range(len(programs)))
    for index, (tag, expected_kind, sql, parameters, expected_count) in enumerate(profiles):
        for first, second in zip(publishers, (*publishers[1:], publishers[0])):
            base = 95000 + first * 10 + index * 100
            operations = {key: str(base + i) for i, key in enumerate(('job', 'pin', 'append'))}
            if tag == 'document_revision':
                operations['release'] = str(base + 3)
            frozen = invoke(first, action='prepare_select', queue=declarations['queue'],
                            source={tag: declarations['sources'][tag]}, sql=sql,
                            parameters=parameters, operations=operations)
            receipt = invoke(second, action='publish_select', **frozen)
            assert receipt == invoke(first, action='publish_select', **frozen)
            assert receipt['operation'] == operations['append'] and int(receipt['next']) == int(receipt['first']) + 1
            reference = frozen['reference']
            assert reference['kind'] == expected_kind, reference
            deadline = time.monotonic() + 60
            while True:
                reply = invoke(0, awaiting_job=True, **invoke(second, action='status', reference=reference))
                if reply.get('phase') == 'complete':
                    break
                assert (reply == dict(pending=True) or reply == dict(phase='running')) and time.monotonic() < deadline, reply
                time.sleep(.1)
            rows, cursor = [], None
            for _ in range(2):
                page = invoke(second, **invoke(first, action='read', reference=reference, cursor=cursor))
                _, batches = read_stream(base64.b64decode(page['arrow'], validate=True))
                rows.extend(arrow_cell(batch.column(0), i, {'uint64': {}}) for batch in batches for i in range(batch.num_rows))
                cursor = page['cursor']
                if cursor['done']:
                    assert page['total'] == '1'
                    break
            assert rows == [bytes([3]) + expected_count.to_bytes(8, 'little')] and cursor['done']
    observed_original = [result for result in decoded if result[0] == 'original']
    check('query-abi', {
        'rows': min(rows for _, rows, _ in observed_original),
        'segments': min(pages for _, _, pages in observed_original),
        'reader_rotations': len(observed_original),
        'joined_rotations': decoded.count(('joined',1,2)),
        'terminal_reopens': terminal_reopens,
        'cancellation_observations': cancellations,
    })
    check('signed-retained-result-ring', {
        'original_reads': decoded.count(('original',41,6)),
        'queued_reads': decoded.count(('queued',2,3)),
        'requesters': len(programs),
    })
    print('Installed Python, Node, Ruby, Rust, Java, .NET, Erlang, Elixir, C and C++ exchanged signed requests, exact Arrow pages, terminal cursors and original cancellation decisions.')


if __name__ == '__main__':
    node, caller, query_host, server, packages = [Path(path).resolve(strict=True) for path in sys.argv[1:]]
    run(node, caller, 'retained-host', str(query_host), str(server),
        retained_consumer=lambda *args: exercise(packages, *args))
