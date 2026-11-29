# Java public SDK examples

The service stores its total as an unsigned 64-bit application value. The
requester records its call correlation in KV and checks the responder before
recording the reply. The Table actor accepts insert, update and delete casts
for its declared Table. Each handler commits its input, state and outgoing
messages through one Station transaction. [Application message formats](../README.md)

Build the example JAR with `just bindings::java-build`. Place the example,
client, Station, native host and Gson JARs in `lib/`. Each invocation needs the
authority URL, actor role, signing seed path, saved actor binding, peer binding
and number of committed steps to process. An optional final argument sets the
per-request transport timeout in milliseconds.

```sh
java -cp 'lib/*' io.transit.examples.CounterMain "$URL" service service.seed service.binding requester.binding 1
java -cp 'lib/*' io.transit.examples.CounterMain "$URL" requester requester.seed requester.binding service.binding 1
java -cp 'lib/*' io.transit.examples.CounterMain "$URL" table table.seed table.binding table.binding 1
```

The deployment provisions each actor and its grants. A replacement opens the
same saved binding. After an uncertain operation the caller needs that binding
to inspect durable progress before making another decision. Keep private signing
seeds outside source control.
