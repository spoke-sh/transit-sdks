"""Destroy and reopen installed Rust sessions after independent application codec failures."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

from sdk.direct_sdk_catalog import install_rust, reject_rust_consumer
from storage.tables.direct_table_service import run


def exercise(cases, node, caller, packages):
    with tempfile.TemporaryDirectory(prefix="transit-rust-lifetime-") as directory:
        target = Path(directory) / "application"
        env, host = install_rust(packages, target, "lifetime_host.rs", example_codecs=True,
                                 modules=(("native_lifetime.rs", "rust_native_lifetime.rs"),))
        reject_rust_consumer(target, env, """
use transit_station_sdk::Codec;
fn wrong_type() { let _ = transit_sdk_examples::codecs::U64Codec.encode(&true); }
""", "mismatched types")

        def malformed_input(authority, profile, url, restart):
            def phase(name):
                subprocess.run([authority, url, "station-transaction-" + name + "-exception", profile],
                               check=True, timeout=180)
            phase("setup")
            binding = Path(f"{profile}.station-exception.binding")
            original = binding.read_bytes()
            seed = profile.parent / "lifetime.seed"
            with seed.open("x") as output:
                os.fchmod(output.fileno(), 0o600)
                output.write("1d" * 32)
            subprocess.run([host, url, seed, binding], cwd=target, env=env, check=True, timeout=180)
            restart()
            phase("recover")
            phase("verify")
            assert binding.read_bytes() == original

        for index in range(cases):
            run(node, caller, "station-transaction", station_case=malformed_input)
            print(f"Rust lifetime: {index + 1}/{cases} independent histories verified.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=int, default=128)
    parser.add_argument("--node", required=True)
    parser.add_argument("--caller", required=True)
    parser.add_argument("--artifacts", required=True, type=Path)
    args = parser.parse_args()
    if not 1 <= args.cases <= 1024:
        parser.error("--cases must be in 1..1024")
    exercise(args.cases, args.node, args.caller, args.artifacts.resolve(strict=True))
