"""Exercise Transit-owned query/catalog schedules with SDK-installed callers."""
import argparse
import subprocess
import sys

from harness.native_artifacts import prepare
from sdk.paths import ROOT, TRANSIT
from sdk.consumer_registry import STATION_LANGUAGES


def station_family(family, artifacts, clients, server, *, examples=False):
    """Run the signed installers with the selected client and service publication."""
    authority, _ = prepare("authority", "ReleaseSafe")
    node = authority / "tests/native-authority-fixture"
    prefix = ROOT / ".cache/fixtures/ReleaseSafe"
    subprocess.run(["zig", "build", "direct-table-proof", "-Dsdk-examples=false", "-Doptimize=ReleaseSafe",
                    "--prefix", prefix], check=True, cwd=TRANSIT)
    caller = prefix / "bin/transit-direct-table-proof"
    for language in STATION_LANGUAGES[family]:
        def driver(script, *args):
            subprocess.run([sys.executable, "-B", "tests/runner/launch.py", "tests/sdk/" + script,
                            node, caller, *args], check=True, cwd=ROOT)
        driver("station_behavior.py", language, artifacts)
        driver("station_capture.py", clients / "bin/transit-station-grpc-worker", language, artifacts,
               clients / "bin/transit-station-http-worker", server)
        if examples and language != "cpp":
            driver("station_examples.py", artifacts, "--language", "c/c++" if language == "c" else language)


def run(schedule, arguments):
    optimize = "Debug" if schedule == "native" else "ReleaseSafe"
    clients, _ = prepare("clients", optimize)
    authority, _ = prepare("authority", optimize)
    node = authority / "tests/native-authority-fixture"
    station = clients / "lib/libtransit_station.so"
    host = clients / "bin/transit-station-host"
    prefix = ROOT / ".cache/fixtures" / optimize
    if schedule == "native":
        targets = ["direct-table-proof", "transit-query-host"]
        driver = "tests/sdk/bindings.py"
        args = [node, prefix / "bin/transit-direct-table-proof", station, host,
                prefix / "bin/transit-query-host", authority / "bin/transit"]
    else:
        targets = ["test-operation-fixture"]
        if schedule == "unified":
            targets.extend(["unified-query-proof", "transit-query-host"])
            driver = "upstream/tests/query/unified/unified_query.py"
            args = [node, prefix / "bin/transit-query-host", prefix / "bin/transit-unified-query-proof", host, station]
            if "--compound" in arguments:
                args.extend(["--shell", prefix / "tests/operation-fixture"])
        else:
            targets.append("direct-table-proof")
            args = [node, prefix / "bin/transit-direct-table-proof"]
            driver = "upstream/tests/storage/tables/direct_table_service.py"
            if schedule == "captured":
                driver = "upstream/tests/query/execution/direct_captured_query.py"
            elif schedule == "retained-results":
                targets.append("transit-query-host")
                driver = "tests/sdk/retained_results.py"
                args.extend([prefix / "bin/transit-query-host", authority / "bin/transit"])
            elif schedule == "rust-lifetime":
                driver = "tests/sdk/consumers/rust/rust_station_lifetime.py"
                args = ["--node", node, "--caller", prefix / "bin/transit-direct-table-proof"]
            elif schedule == "preparation":
                driver = "tests/sdk/station_capture.py"
                args.insert(0, "--preparation")
            elif schedule in ("capture", "rpc-notification"):
                driver = "tests/sdk/station_capture.py"
                args.append(clients / "bin/transit-station-grpc-worker")
                if schedule == "rpc-notification":
                    args.insert(0, "--notification")
                else:
                    arguments.extend([clients / "bin/transit-station-http-worker", authority / "bin/transit"])
            elif schedule == "examples":
                driver = "tests/sdk/station_examples.py"
            elif schedule in ("behavior", "documents"):
                driver = "tests/sdk/station_behavior.py"
                if schedule == "documents":
                    arguments.append("--documents")
            elif schedule == "document-native":
                driver = "upstream/tests/runtime/station/behavior_abi.py"
                args.extend([station, host, "--documents"])
            elif schedule == "relational":
                args.extend(["relational-" + arguments.pop(0), station, host])
    subprocess.run(["zig", "build", *targets, "-Dsdk-examples=false", f"-Doptimize={optimize}",
                    "--prefix", prefix], check=True, cwd=TRANSIT)
    subprocess.run([sys.executable, "-B", "tests/runner/launch.py", driver, *args, *arguments], cwd=ROOT, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("schedule", choices=("catalog", "relational", "retained-results", "captured", "unified", "native", "behavior", "documents", "document-native", "capture", "preparation", "rpc-notification", "rust-lifetime", "examples"))
    parser.add_argument("arguments", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    run(args.schedule, args.arguments)
