"""Run an installed caller against authenticated HTTP and gRPC peers across worker replacement."""
from pathlib import Path
import shutil
import subprocess
import sys

from runtime.station.transactional import exercise_http, exercise_preparation
from runtime.station.transactional_rpc import METHODS, qualify
from sdk.direct_sdk_catalog import c_application, install_beam, install_c, install_dotnet, install_java, install_node, install_python, install_ruby, install_rust, reject_rust_consumer
from sdk.consumers.c.capture_fixture import inputs
from sdk.paths import ROOT
from storage.tables.direct_table_service import run


def exercise(worker, language, packages, caller, profile, url, restart, *, http=None, server=None, retry=False):
    root = profile.parent / 'installed-capture'
    if language == 'python':
        executable, env, _ = install_python(packages, root)
        host = root / 'capture_host.py'
        command = [executable, '-IB', host]
    elif language == 'node':
        env, _ = install_node(packages, root)
        host = root / 'capture_host.mjs'
        command = ['node', host]
    elif language == 'dotnet':
        env, app = install_dotnet(packages, root, ('CaptureHost.cs',))
        command = ['dotnet', app / 'Consumer.dll']
    elif language in ('erlang','elixir'):
        env, classes = install_beam(packages, root, ('beam_capture_host.erl',), ('elixir_behavior_adapter.ex','elixir_capture_adapter.ex'))
        if language == 'erlang':
            command = ['erl','-noshell','-pa',classes,'-eval',
                       'beam_capture_host:main(transit_behavior,transit_capture,transit_catalog,transit_grpc,transit_http,init:get_plain_arguments()), halt().','-extra']
        else:
            command = ['elixir','-pa',classes,'-e',
                       ':beam_capture_host.main(ElixirBehaviorAdapter, ElixirCaptureAdapter, ElixirBehaviorAdapter, ElixirCaptureAdapter, ElixirCaptureAdapter, System.argv())','--']
    elif language == 'rust':
        env, executable = install_rust(packages, root, 'capture_host.rs')
        command = [executable]
        reject_rust_consumer(root, env, """
use transit_station_sdk::{catalog::Client, replay::{Policy, Reference}};
fn overlap(client: &mut Client, reference: &Reference) {
    let mut reader = client.open_replay(reference, Policy::Captured).unwrap();
    client.describe().unwrap();
    reader.read().unwrap();
}""", 'cannot borrow `*client` as mutable more than once')
    elif language == 'ruby':
        env, _ = install_ruby(packages, root)
        host = root / 'capture_host.rb'
        command = ['ruby', host]
    elif language == 'java':
        env, java = install_java(packages, root, ('CaptureHost.java',))
        command = [*java, 'CaptureHost']
    elif language in ('c', 'cpp'):
        env, prefix = install_c(packages, root)
        source = 'capture_host.' + ('c' if language == 'c' else 'cpp')
        command = [c_application(root, (env, prefix), language, source)]
    else:
        raise ValueError('Unknown installed capture caller: ' + language)
    if language in ('python', 'node', 'ruby'):
        shutil.copy2(ROOT / 'tests/sdk/consumers' / language / host.name, host)

    def consumer(phase, endpoint, base):
        extra = inputs(phase, base) if language in ('c', 'cpp', 'java', 'ruby', 'rust', 'dotnet','erlang','elixir') else []
        subprocess.run([*command, phase, endpoint, base, *extra], cwd=root, env=env,
                       check=True, timeout=180)

    if http is None:
        if retry:
            qualify(worker, *METHODS[0], caller, profile, url, restart, retry=True, policy_consumer=consumer)
        else:
            qualify(worker, *METHODS[0], caller, profile, url, restart, consumer=consumer)
    else:
        outcome = exercise_http(caller, http, server, profile, url, restart, "http_success", (), consumer=consumer)
        assert outcome['passed'] and outcome['peer_requests'] == 1
        print(f'{language}: one authenticated HTTP request and one offline replay verified.', flush=True)


def preparation(packages, caller, profile, url, restart):
    root = profile.parent / 'installed-preparation'
    executable, env, _ = install_python(packages, root)
    host = root / 'preparation_host.py'
    shutil.copy2(ROOT / 'tests/sdk/consumers/python' / host.name, host)

    def consumer(phase, endpoint, base):
        subprocess.run([executable, '-IB', host, phase, endpoint, base], cwd=root, env=env, check=True, timeout=180)

    result = exercise_preparation(caller, profile, url, restart, consumer)
    assert result["passed"]
    print("Installed Python recovered and settled both preparation failures.", flush=True)


if __name__ == '__main__':
    if sys.argv[1] == '--preparation':
        node, caller, packages = [str(Path(p).resolve(strict=True)) for p in sys.argv[2:]]
        run(node, caller, 'station-transaction', station_case=lambda *args: preparation(packages, *args))
        raise SystemExit(0)
    node, caller, worker, language, packages, *http_tools = sys.argv[1:]
    node, caller, worker, packages = [str(Path(p).resolve(strict=True)) for p in (node, caller, worker, packages)]
    run(node, caller, 'station-transaction', station_case=lambda *args: exercise(worker, language, packages, *args))
    run(node, caller, 'station-transaction', station_case=lambda *args: exercise(worker, language, packages, *args, retry=True))
    if http_tools:
        http, server = (str(Path(p).resolve(strict=True)) for p in http_tools)
        run(node, caller, 'station-transaction', station_case=lambda *args: exercise(worker, language, packages, *args, http=http, server=server))
