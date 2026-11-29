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
    public enum Disposition { OBSERVED, CLOSED_UNKNOWN, NOT_DISPATCHED, CANCELLED, ABANDONED }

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
    public enum Reason { RETRY, REDIRECT, RECONCILE, CANCEL }
    public record Lineage(BigInteger root, BigInteger parent, BigInteger child, long ordinal, Reason reason,
                          BigInteger policy, BigInteger policyRevision, Bytes rootDigest, Bytes parentDigest,
                          Bytes childDigest, Bytes requestDigest, String rootInput) {}
    public record PreparationFailure(Bytes declaration, Bytes proposal, String input, JsonObject diagnostic) {
        public PreparationFailure { diagnostic = diagnostic.deepCopy(); }
        @Override public JsonObject diagnostic() { return diagnostic.deepCopy(); }
        static PreparationFailure read(JsonElement value, Declaration original) {
            var row = object(value);
            var diagnostic = object(row.get("diagnostic"));
            var id = object(diagnostic.get("identity"));
            if (!"exchange.preparation_failed".equals(string(diagnostic.get("code"))) || !"prepare".equals(string(diagnostic.get("stage")))
                    || !"not_applicable".equals(string(diagnostic.get("outcome"))) || !"domain_status".equals(string(diagnostic.get("evidence")))
                    || !"exchange".equals(string(id.get("domain"))) || !original.wire().get("id").equals(id.get("id"))
                    || !original.wire().get("input").equals(row.get("input"))) throw incompatible("capture-preparation");
            return new PreparationFailure(digestHex(row.get("declaration")), digestHex(row.get("proposal")), object(row.get("input")).toString(), diagnostic);
        }
    }
    public static final class PreparationRefused extends RuntimeException {
        private static final long serialVersionUID = 1L;
        @SuppressWarnings("serial")
        private final PreparationFailure failure;
        PreparationRefused(PreparationFailure failure) { super("Exchange preparation was refused"); this.failure = failure; }
        public PreparationFailure failure() { return failure; }
        @java.io.Serial private void writeObject(java.io.ObjectOutputStream out) throws java.io.IOException {
            throw new java.io.NotSerializableException("Inspect the original capture preparation evidence");
        }
    }
    static CompletableFuture<Optional<PreparationFailure>> preparationFailure(Catalog.Client client, Declaration original) {
        var action = obj("preparation_failure", original.wire());
        return client.behaviorWork(bridge -> {
            var response = object(bridge.port.request(obj("capture", action), "capture-preparation", false, "CaptureResult"));
            return optional(result(response, "preparation_failure"), v -> PreparationFailure.read(v, original));
        });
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
            catch (PreparationRefused refusal) { throw refusal; }
            catch (RuntimeException | OutOfMemoryError error) { throw new Uncertain(saved, error); }
        });
    }
    static CompletableFuture<Void> control(Catalog.Client client, String operation, Declaration declaration) {
        return change(client, obj(operation, declaration.wire()), v -> {
            if (!v.equals(obj("done", obj()))) throw incompatible("capture-receipt");
            return null;
        });
    }
    static CompletableFuture<Void> attempts(Catalog.Client client, Declaration original, long limit) {
        if (limit < 1 || limit > 0xffff_ffffL) throw new IllegalArgumentException("Invalid attempt limit");
        return change(client, obj("attempts", obj("capture", original.wire(), "limit", limit)), v -> {
            if (!v.equals(obj("done", obj()))) throw incompatible("capture-attempts");
            return null;
        });
    }
    static CompletableFuture<Lineage> followup(Catalog.Client client, Request parent, Reason reason, Request child) {
        var protocol = parent.declaration.protocol();
        if (child.declaration.protocol() != protocol || (protocol == Protocol.GRPC && reason != Reason.RETRY))
            throw new IllegalArgumentException("Invalid Exchange followup");
        var action = obj("followup", obj("parent", parent.declaration.wire(), "reason", Logical.tag(reason),
            "parent_http_route", protocol == Protocol.HTTP ? parent.request.getAsJsonObject("http").get("route") : JsonNull.INSTANCE,
            "first", child.action(0).get("prepare")));
        return change(client, action, v -> {
            var link = object(result(v, "lineage"));
            var decision = object(link.get("decision"));
            if (!link.get("parent").equals(parent.declaration.wire().get("id")) || !link.get("child").equals(child.declaration.wire().get("id"))
                    || !Logical.tag(reason).equals(string(decision.get("reason")))) throw incompatible("capture-lineage");
            return new Lineage(wide(link.get("root")), wide(link.get("parent")), wide(link.get("child")), number(link.get("ordinal"), 2),
                reason, wide(decision.get("policy")), wide(decision.get("revision")), digestHex(link.get("root_digest")),
                digestHex(link.get("parent_digest")), digestHex(link.get("child_digest")), digestHex(decision.get("context")),
                object(link.get("root_input")).toString());
        });
    }
    static CompletableFuture<Receipt> prepare(Catalog.Client client, Request request, long ordinal) {
        return change(client, request.action(ordinal), v -> {
            if (v.has("preparation_failure")) throw new PreparationRefused(PreparationFailure.read(v.get("preparation_failure"), request.declaration));
            var prepared = object(result(v, "prepared"));
            if (number(prepared.get("ordinal"), 0) != ordinal) throw incompatible("capture-member-ordinal");
            return new Receipt(digestHex(prepared.get("declaration")), ordinal, bool(prepared.get("last")));
        });
    }
}
