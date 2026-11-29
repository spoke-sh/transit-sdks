package io.transit.sdk.station;

import com.google.gson.*;
import io.transit.client.TransitException;
import java.math.BigInteger;
import java.util.*;
import java.util.concurrent.CompletableFuture;
import java.util.function.Function;
import static io.transit.client.internal.Values.*;
import static io.transit.sdk.station.CatalogValues.*;

/** Recorded HTTP and gRPC Exchange declarations and transaction-bound outcomes. */
public final class Capture {
    private Capture() {}
    public enum Protocol { HTTP, GRPC }
    public enum Disposition { OBSERVED, CLOSED_UNKNOWN, CANCELLED, ABANDONED }

    public static final class Declaration {
        private final JsonObject original;
        private final Protocol protocol;
        private final long maxMembers;
        private Declaration(JsonObject value) {
            validate("CaptureAction", obj("create", value));
            Catalog.definition(string(value.get("definition")));
            wide(value.get("namespace")); wide(value.get("id")); wide(value.get("pid"));
            wide(value.get("deadline_ms")); zero(value.get("writer"));
            digestHex(value.get("endpoint")); digestHex(value.get("policy"));
            var limits = value.getAsJsonObject("limits");
            wide(limits.get("capture_bytes")); number(limits.get("segment_bytes"), 1);
            maxMembers = number(limits.get("segments"), 1);
            protocol = switch (Math.toIntExact(number(value.get("protocol"), 1))) {
                case 1 -> Protocol.HTTP;
                case 2 -> Protocol.GRPC;
                default -> throw new IllegalArgumentException("Unknown capture protocol");
            };
            original = value;
        }
        public static Declaration restore(String saved) { return new Declaration(parseSaved(text(saved, 16384))); }
        public String save() { return original.toString(); }
        public Protocol protocol() { return protocol; }
        public long maxMembers() { return maxMembers; }
        public Replay.Reference replay(Bytes chain) { return new Replay.Reference(this, chain); }
        JsonObject wire() { return original; }
    }

    public static final class Request {
        private final Declaration declaration;
        private final JsonObject request;
        private final Optional<Bytes> trust;
        public Request(Declaration declaration, String savedRoute, Optional<Bytes> trust, Bytes metadata, Bytes data) {
            this.declaration = Objects.requireNonNull(declaration);
            this.trust = Objects.requireNonNull(trust);
            trust.ifPresent(v -> { if (v.size() != 32) throw new IllegalArgumentException("Expected a trust digest"); });
            var route = parseSaved(text(savedRoute, 65536));
            var ca = object(route.get("endpoint")).get("ca_file");
            if (ca != null && !ca.isJsonNull()) throw new IllegalArgumentException("Use the installed trust digest");
            boolean grpc = declaration.protocol() == Protocol.GRPC;
            if (metadata.size() < 1 || metadata.size() > 8192 || data.size() > (grpc ? 65544 : 65536))
                throw new IllegalArgumentException("Invalid capture metadata or data length");
            request = obj(Logical.tag(declaration.protocol()), obj("route", route, "metadata", Behavior.binary(metadata),
                grpc ? "batch" : "body", obj("base64", Base64.getEncoder().encodeToString(data.copy()))));
        }
        JsonObject action(long ordinal) {
            if (ordinal < 0 || ordinal >= declaration.maxMembers()) throw new IllegalArgumentException("Invalid capture ordinal");
            return obj("prepare", obj("capture", declaration.wire(), "ordinal", ordinal,
                    "trust_digest", trust.map(Catalog::hex).orElse(null), "request", request));
        }
    }
    public record Receipt(Bytes declaration, long ordinal, boolean last) {}
    public record Coverage(long members, BigInteger bytes, Bytes chain) {
        static Coverage decode(JsonElement raw) {
            var row = object(raw);
            return new Coverage(number(row.get("members"), 0), zero(row.get("bytes")), digestHex(row.get("chain")));
        }
    }
    public record Terminal(long ordinal, long kind, long code) {}
    public record Failure(String reason, Coverage prefix) {}
    public record Outcome(Bytes declaration, Optional<BigInteger> effect, Optional<BigInteger> attempt,
                          Disposition disposition, Coverage coverage, Optional<Terminal> terminal, Optional<Failure> failure) {
        static Outcome decode(JsonObject response) {
            var row = object(result(response, "outcome"));
            var coverage = Coverage.decode(row.get("coverage"));
            var terminal = optional(row.get("terminal"), raw -> {
                var t = object(raw);
                var ordinal = number(t.get("ordinal"), 0);
                if (ordinal + 1 != coverage.members()) throw incompatible("capture-terminal-ordinal");
                return new Terminal(ordinal, number(t.get("kind"), 1), number(t.get("code"), 1));
            });
            var effect = optional(row.get("effect"), CatalogValues::wide);
            var attempt = optional(row.get("attempt"), CatalogValues::wide);
            var disposition = Logical.variant(Disposition.class, row.get("disposition"));
            if (disposition == Disposition.OBSERVED && (effect.isEmpty() || attempt.isEmpty() || terminal.isEmpty()))
                throw incompatible("capture-observation");
            var failure = optional(row.get("failure"), raw -> {
                var f = object(raw);
                return new Failure(string(f.getAsJsonObject("cause").get("reason")), Coverage.decode(f.get("prefix")));
            });
            return new Outcome(digestHex(row.get("capture")), effect, attempt, disposition, coverage, terminal, failure);
        }
    }

    public static final class Uncertain extends RuntimeException {
        private static final long serialVersionUID = 1L;
        private final String original;
        private Uncertain(String original, Throwable cause) {
            super("Inspect the original Exchange declaration and request member", cause);
            this.original = original;
        }
        public String savedAction() { return original; }
    }

    private static <T> CompletableFuture<T> change(Catalog.Client client, JsonObject action, Function<JsonObject,T> decode) {
        validate("CaptureAction", action);
        String saved = action.toString();
        return client.behaviorWork(bridge -> {
            JsonElement response;
            try { response = bridge.port.request(obj("capture", action), "capture-" + tag(action), true, "CaptureResult"); }
            catch (TransitException error) {
                if (error.kind() == TransitException.Kind.UNKNOWN_OUTCOME) throw new Uncertain(saved, error);
                throw error;
            } catch (OutOfMemoryError error) { throw new Uncertain(saved, error); }
            try { return decode.apply(object(response)); }
            catch (RuntimeException | OutOfMemoryError error) { throw new Uncertain(saved, error); }
        });
    }
    static CompletableFuture<Void> control(Catalog.Client client, String operation, Declaration declaration) {
        return change(client, obj(operation, declaration.wire()), v -> {
            if (!v.equals(obj("done", obj()))) throw incompatible("capture-receipt");
            return null;
        });
    }
    static CompletableFuture<Receipt> prepare(Catalog.Client client, Request request, long ordinal) {
        return change(client, request.action(ordinal), v -> {
            var prepared = object(result(v, "prepared"));
            if (number(prepared.get("ordinal"), 0) != ordinal) throw incompatible("capture-member-ordinal");
            return new Receipt(digestHex(prepared.get("declaration")), ordinal, bool(prepared.get("last")));
        });
    }
}
