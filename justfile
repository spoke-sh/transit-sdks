set shell := ["bash", "-euo", "pipefail", "-c"]

mod bindings 'tasks/bindings.just'
mod test 'tasks/test.just'
mod ci 'tasks/ci.just'

[default]
default:
    @just --list

# Fetch the reviewed runtime inputs and install the locked Node dependencies.
prepare:
    python3 -B tasks/prepare.py
    vp install --frozen-lockfile

# Check exact internal package pins against the runtime version.
versions:
    python3 -B tasks/version.py

doctor:
    zig version
    just --version
    python3 -V
    node --version
    vp --version
    go version
    rustc -V
    ruby -v
    javac -version
    dotnet --version
    elixir --version
    cc --version
