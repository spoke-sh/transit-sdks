"""Installed callers supplied to Transit's public-boundary domain schedules."""
from sdk import direct_sdk_catalog, sdk_unified as unified
from sdk.consumers.python.python_direct_capture import run as python_capture
from sdk.paths import ROOT
from sdk.sdk_relational import exercise as relational

ruby_capture = ROOT / "tests/sdk/consumers/ruby/ruby_direct_capture.rb"

catalog = {
    "sdk-python": direct_sdk_catalog.exercise,
    "sdk-node": direct_sdk_catalog.exercise_node,
    "sdk-ruby": direct_sdk_catalog.exercise_ruby,
    "sdk-java": direct_sdk_catalog.exercise_java,
    "sdk-dotnet": direct_sdk_catalog.exercise_dotnet,
    "sdk-rust": direct_sdk_catalog.exercise_rust,
    "sdk-beam": direct_sdk_catalog.exercise_beam,
    "sdk-c": direct_sdk_catalog.exercise_c,
}
