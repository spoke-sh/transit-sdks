# Installation and callback ownership

Install the matching native and C SDK packages into the same prefix. Set
`PKG_CONFIG_PATH` to its `lib/pkgconfig` directory. Compile the application
with the flags returned by `pkg-config --cflags --libs transit-station-c`.
The SDK resolves native libraries from the installation. Public symbols carry
the shared contract definition so mismatched native definitions fail before work.

Restore the deployment with `transit_station_binding_restore`. Read its connection and principal with `transit_station_binding_connection`, open the catalog client with its credential, then use `transit_station_behavior_bind`.
Bootstrap the bound actor once. Inspect its completed count, current turn and
blocked or retired state. The activation generation and current grants fence
replacement hosts.

`transit_station_behavior_step` invokes the handler when a Queue input is ready. The callback
can read its staged changes. A normal return requests commitment. A handler
failure follows the selected block-input or stop policy. A recovering step
resolves original work. Idle, blocked, recovering and committed are distinct
outcomes. A lost reply leaves the original activation and claim turn available
for reconciliation.

Input bytes are borrowed for the callback. Use `transit_station_turn_retain` before keeping a turn pointer, then release it with `transit_station_turn_release`. A retained turn rejects a late write or a write from another thread.
Release a settled payload claim using its original claim turn. A repeated
release returns the same receipt. Peers are addressed through their recorded
bindings. Check the reply origin and saved correlation before applying a reply.
