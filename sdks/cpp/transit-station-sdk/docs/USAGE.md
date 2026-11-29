# Installation and callback ownership

Install the matching native, C and C++ SDK packages into the same prefix. Set
`PKG_CONFIG_PATH` to its `lib/pkgconfig` directory. Compile the application
with the flags returned by `pkg-config --cflags --libs transit-station-cpp`.
The SDK resolves native libraries from the installation. Public symbols carry
the shared contract definition so mismatched native definitions fail before work.

Restore the declaration with `Binding::restore`, obtain its connection and principal from `caller()`, then call `Behavior::bind` with the authenticated catalog client.
Bootstrap the bound actor once. Inspect its completed count, current turn and
blocked or retired state. The activation generation and current grants fence
replacement hosts.

`Behavior::step` invokes the handler when a Queue input is ready. The callback
can read its staged changes. A normal return requests commitment. A handler
failure follows the selected block-input or stop policy. A recovering step
resolves original work. Idle, blocked, recovering and committed are distinct
outcomes. A lost reply leaves the original activation and claim turn available
for reconciliation.

A copy of `Turn` owns the callback reference and its input. Work after callback return or on another thread fails.
Release a settled payload claim using its original claim turn. A repeated
release returns the same receipt. Peers are addressed through their recorded
bindings. Check the reply origin and saved correlation before applying a reply.
