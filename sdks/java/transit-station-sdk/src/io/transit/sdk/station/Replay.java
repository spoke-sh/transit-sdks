package io.transit.sdk.station;

import com.google.gson.*;
import io.transit.client.TransitException;
import io.transit.client.internal.Worker;
import java.math.BigInteger;
import java.util.*;
import java.util.concurrent.CompletableFuture;
import static io.transit.client.internal.Values.*;
import static io.transit.sdk.station.CatalogValues.*;

/** A bounded reader for one authorized Exchange transcript and terminal chain. */
public final class Replay {
    private Replay() {}
    public enum Policy { CAPTURED, REQUIRE_UNREDACTED }
    public record Reference(Capture.Declaration declaration, Bytes chain) {
        public Reference {
            Objects.requireNonNull(declaration);
            if (chain.size() != 32) throw new IllegalArgumentException("Expected the terminal chain digest");
        }
        public String save() { return obj("capture", declaration.wire(), "chain", Catalog.hex(chain)).toString(); }
        public static Reference restore(String saved) {
            var ref = parseSaved(text(saved, 16384));
            if (!ref.keySet().equals(Set.of("capture", "chain"))) throw new IllegalArgumentException("Invalid replay reference");
            return new Reference(Capture.Declaration.restore(ref.get("capture").toString()), digestHex(ref.get("chain")));
        }
    }
    public sealed interface Item permits Member, Completion {}
    public record Member(long ordinal, Capture.Protocol protocol, String kind, Bytes bytes) implements Item {}
    public record Completion(Capture.Protocol protocol, int status, Capture.Coverage coverage) implements Item {}

    private static JsonObject call(Bridge bridge, JsonObject action) {
        return object(bridge.port.request(obj("replay", action), "replay-" + tag(action), false, "ReplayResult"));
    }
    public static final class Reader implements AutoCloseable {
        private final Catalog.Client client;
        private final Reference reference;
        private final BigInteger scope;
        private final Capture.Coverage coverage;
        private long ordinal;
        private BigInteger size = BigInteger.ZERO;
        private boolean failed;
        private boolean closed;
        private volatile Completion completion;
        Reader(Catalog.Client client, Bridge bridge, Reference reference, Policy policy) {
            this.client = client;
            this.reference = reference;
            var action = obj("open", obj("capture", reference.declaration().wire(), "chain", Catalog.hex(reference.chain()), "policy", Logical.tag(policy)));
            var opened = object(result(call(bridge, action), "opened"));
            scope = wide(opened.get("scope"));
            try {
                coverage = Capture.Coverage.decode(opened.get("coverage"));
                if (!reference.chain().equals(coverage.chain())) throw incompatible("replay-chain");
            } catch (RuntimeException | Error error) {
                try { close(bridge); } catch (RuntimeException cleanup) { error.addSuppressed(cleanup); }
                throw error;
            }
        }
        public Capture.Coverage coverage() { return coverage; }
        public Optional<Completion> completion() { return Optional.ofNullable(completion); }
        public CompletableFuture<Item> read() {
            return client.behaviorWork(bridge -> {
                if (closed || failed || completion != null) throw new TransitException(TransitException.Kind.CLOSED, "replay-read");
                try { return decode(call(bridge, obj("next", scope.toString()))); }
                catch (RuntimeException | Error error) { failed = true; throw error; }
            });
        }
        private Item decode(JsonObject raw) {
            var protocol = reference.declaration().protocol();
            String name = Logical.tag(protocol);
            if (raw.has("member")) {
                var member = object(result(raw, "member"));
                var bytes = Behavior.binary(member.get("bytes"));
                var nextSize = size.add(BigInteger.valueOf(bytes.size()));
                if (number(member.get("ordinal"), 0) != ordinal || ordinal >= coverage.members()
                        || bytes.size() > 16384 || nextSize.compareTo(coverage.bytes()) > 0)
                    throw incompatible("replay-member");
                var kind = string(result(object(member.get("kind")), name));
                var item = new Member(ordinal, protocol, kind, bytes);
                ordinal++;
                size = nextSize;
                return item;
            }
            var terminal = object(result(raw, "complete"));
            if (ordinal != coverage.members() || !size.equals(coverage.bytes()) || !coverage.equals(Capture.Coverage.decode(terminal.get("coverage"))))
                throw incompatible("replay-terminal-coverage");
            var status = number(object(result(object(terminal.get("terminal")), name)).get("status"), protocol == Capture.Protocol.GRPC ? 0 : 200);
            if (status > (protocol == Capture.Protocol.GRPC ? 16 : 599)) throw incompatible("replay-status");
            completion = new Completion(protocol, (int)status, coverage);
            return completion;
        }
        private Void close(Bridge bridge) {
            if (!closed) {
                if (!call(bridge, obj("close", scope.toString())).equals(obj("closed", obj()))) throw incompatible("replay-close");
                closed = true;
            }
            return null;
        }
        public CompletableFuture<Void> closeAsync() { return client.behaviorWork(this::close); }
        @Override public void close() { client.checkBlockingClose(); Worker.await(closeAsync()); }
    }
}
