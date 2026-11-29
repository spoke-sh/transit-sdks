package io.transit.sdk.station;

import com.google.gson.*;
import io.transit.client.TransitException;
import java.math.BigInteger;
import java.util.*;
import java.util.concurrent.CompletableFuture;
import java.util.function.Consumer;
import java.util.function.Function;
import static io.transit.client.internal.Values.*;
import static io.transit.sdk.station.CatalogValues.*;

/** A signed activation of a declared Queue-backed actor. */
public final class Behavior {
    private Behavior() {}
    public enum Step { IDLE, COMMITTED, RECOVERING, BLOCKED }
    public enum Policy { BLOCK_INPUT, STOP }
    public enum WaitPhase { WAITING, REPLIED, TIMED_OUT, CANCELLED }
    public record Partition(Catalog.Interpretation interpretation, long index) {
        public Partition {
            Objects.requireNonNull(interpretation);
            if (index < 0 || index > 0xffffffffL) throw new IllegalArgumentException("Invalid partition");
        }
        static Partition decode(JsonElement raw) {
            var value = object(raw);
            Catalog.definition(string(value.get("definition")));
            return new Partition(CatalogValues.interpretation(value.get("interpretation")), number(value.get("partition"), 0));
        }
    }
    public record Wait(WaitPhase phase, BigInteger targetPid, Partition targetInbox, Optional<BigInteger> deadlineMillis,
                       Optional<BigInteger> observer, BigInteger createdTurn, BigInteger resolutionTurn) {}
    public enum Kind { CAST, CALL, REPLY, CANCEL, TIMEOUT }
    public record Operation(Catalog.Scope scope, long principal, BigInteger operation) {}
    public record Input(Kind kind, Bytes body, BigInteger correlation, BigInteger claimTurn,
                        Operation source, long ordinal, Partition queue, Optional<Origin> origin) {}
    public sealed interface Origin permits External, Observer, Actor {}
    public record External(BigInteger principal) implements Origin {}
    public record Observer(BigInteger principal) implements Origin {}
    public record Actor(BigInteger realm, BigInteger pid, BigInteger principal, BigInteger generation,
                        long code, Optional<Bytes> workload, Operation transaction) implements Origin {}
    public record Progress(Bytes declaration, boolean initialized, boolean retired, boolean blocked,
                           BigInteger nextTurn, BigInteger completed, Optional<Operation> pending) {}
    public record RowCell(Logical.Field field, Logical.Cell cell) {
        public RowCell { Objects.requireNonNull(field); Objects.requireNonNull(cell); }
    }
    public record Parameter(Logical.Descriptor type, Logical.Atom atom) {
        public Parameter { Objects.requireNonNull(type); Objects.requireNonNull(atom); }
    }

    public static final class Binding {
        private final JsonObject original;
        private final Catalog.Connection connection;
        private final long principal;
        private final BigInteger pid, generation;
        private final String table;
        private Binding(JsonObject original) {
            CatalogValues.validate("BehaviorAction", obj("bind", original));
            JsonObject actor = original.getAsJsonObject("actor"), activation = original.getAsJsonObject("activation");
            Catalog.definition(string(actor.get("definition")));
            JsonObject conn = actor.getAsJsonObject("connection");
            connection = CatalogValues.connection(conn);
            principal = number(conn.get("principal"), 0);
            pid = wide(actor.get("pid"));
            generation = wide(activation.get("generation"));
            table = Catalog.name(string(actor.get("table_name")));
            boolean matchesWorkload = string(actor.get("workload_policy")).equals("fixed")
                    ? actor.get("workload").equals(activation.get("workload"))
                    : actor.get("workload").isJsonNull() && !activation.get("workload").isJsonNull();
            if (!wide(activation.get("realm")).equals(BigInteger.valueOf(connection.scope().resource().realm()))
                    || !zero(activation.get("principal")).equals(BigInteger.valueOf(principal))
                    || !pid.equals(wide(activation.get("pid"))) || !actor.get("code").equals(activation.get("code"))
                    || !matchesWorkload || !activation.get("input").isJsonNull())
                throw new IllegalArgumentException("Activation differs from its actor declaration");
            this.original = original;
        }
        public static Binding restore(String saved) { return new Binding(parseSaved(text(saved, 65536))); }
        public String save() { return original.toString(); }
        public Catalog.Connection connection() { return connection; }
        public long principal() { return principal; }
        public BigInteger pid() { return pid; }
        public BigInteger generation() { return generation; }
        public String tableName() { return table; }
        JsonElement inbox() { return original.getAsJsonObject("actor").get("inbox"); }
    }

    public static final class Uncertain extends RuntimeException {
        private static final long serialVersionUID = 1L;
        private final String savedBinding;
        private final BigInteger claim;
        private Uncertain(Binding binding, BigInteger claim, Throwable cause) {
            super("Resolve the original actor transaction under its saved binding", cause);
            this.savedBinding = binding.save();
            this.claim = claim;
        }
        public Binding binding() { return Binding.restore(savedBinding); }
        public Optional<BigInteger> claimTurn() { return Optional.ofNullable(claim); }
    }
    private static Operation operation(JsonElement raw) {
        var v = object(raw);
        return new Operation(scope(v.get("scope")), number(v.get("principal"), 0), wide(v.get("operation")));
    }
    private static Origin origin(JsonElement raw) {
        var source = object(raw);
        return switch (tag(source)) {
            case "external" -> new External(zero(source.get("external")));
            case "observer" -> new Observer(zero(source.get("observer")));
            case "actor" -> {
                var a = source.getAsJsonObject("actor");
                yield new Actor(wide(a.get("realm")), wide(a.get("pid")), zero(a.get("principal")),
                        wide(a.get("generation")), number(a.get("code"), 1), optional(a.get("workload"), CatalogValues::digestHex),
                        operation(a.get("transaction")));
            }
            default -> throw incompatible("behavior-origin");
        };
    }
    static JsonObject binary(Bytes value) {
        if (value.size() > 65536) throw new IllegalArgumentException("Behavior value exceeds 64 KiB");
        return obj("base64", Base64.getEncoder().encodeToString(value.copy()));
    }
    static Bytes binary(JsonElement raw) {
        var b64 = string(result(raw, "base64"));
        if (b64.length() > 4 * ((65536 + 2) / 3)) throw incompatible("behavior-binary");
        var value = new Bytes(Base64.getDecoder().decode(b64));
        if (!binary(value).equals(raw)) throw incompatible("behavior-binary");
        return value;
    }
    static JsonObject call(Bridge bridge, JsonObject action, boolean mutation) {
        return object(bridge.port.request(obj("behavior", action), "behavior-" + tag(action), mutation, "BehaviorResult"));
    }
    private static void done(JsonObject value) {
        if (!value.equals(obj("done", obj()))) throw incompatible("behavior-result");
    }
    private static Step stepResult(JsonObject value) { return Logical.variant(Step.class, result(value, "result")); }

    public static final class Session {
        private final Catalog.Client client;
        private final Binding binding;
        Session(Catalog.Client client, Bridge bridge, Binding binding) {
            this.client = client;
            this.binding = binding;
            done(call(bridge, obj("bind", binding.original), false));
        }
        public Binding binding() { return binding; }

        private <T> T change(Bridge bridge, JsonObject action, BigInteger claim, Function<JsonObject,T> decode) {
            JsonObject response;
            try { response = call(bridge, action, true); }
            catch (TransitException e) {
                if (e.kind() == TransitException.Kind.UNKNOWN_OUTCOME) throw new Uncertain(binding, claim, e);
                throw e;
            } catch (OutOfMemoryError e) { throw new Uncertain(binding, claim, e); }
            try { return decode.apply(response); }
            catch (RuntimeException | OutOfMemoryError e) { throw new Uncertain(binding, claim, e); }
        }
        private CompletableFuture<Void> control(String name) {
            return client.behaviorWork(bridge -> change(bridge, obj(name, obj()), null, v -> { done(v); return null; }));
        }
        public CompletableFuture<Void> bootstrap() { return control("bootstrap"); }
        public CompletableFuture<Void> retryBlocked() { return control("retry_blocked"); }
        public CompletableFuture<Progress> inspect() {
            return client.behaviorWork(bridge -> {
                var state = object(result(call(bridge, obj("inspect", obj()), false), "state"));
                return new Progress(digestHex(state.get("declaration")), bool(state.get("initialized")), bool(state.get("retired")),
                    bool(state.get("blocked")), wide(state.get("next_turn")), zero(state.get("completed")), optional(state.get("pending"), Behavior::operation));
            });
        }
        public CompletableFuture<Catalog.Position> releaseInput(BigInteger claim) {
            Catalog.positive(claim);
            return client.behaviorWork(bridge -> change(bridge, obj("release_input", claim.toString()), claim, response -> {
                var receipt = object(result(response, "released"));
                var release = receipt.getAsJsonObject("release");
                var original = release.getAsJsonObject("claim");
                var owner = operation(release.get("operation"));
                var before = position(original.get("accepted"));
                var accepted = position(receipt.get("accepted"));
                if (!binding.inbox().equals(original.getAsJsonObject("claim").get("target"))
                    || !owner.scope().equals(binding.connection().scope()) || owner.principal() != binding.principal()
                    || !before.partition().equals(accepted.partition()) || accepted.nextLsn().compareTo(before.nextLsn()) <= 0)
                    throw incompatible("behavior-release");
                return accepted;
            }));
        }
        public CompletableFuture<Step> step(Policy policy, Consumer<Turn> callback) {
            Objects.requireNonNull(policy);
            Objects.requireNonNull(callback);
            return client.behaviorWork(bridge -> {
                var opened = change(bridge, obj("open", Logical.tag(policy)), null, response ->
                    response.has("result") ? stepResult(response) : new Turn(bridge, binding, object(result(response, "ready"))));
                if (opened instanceof Step step) return step;
                var turn = (Turn)opened;
                try { callback.accept(turn); }
                catch (RuntimeException | Error failure) {
                    try { change(bridge, obj("fail", turn.scope), turn.input.claimTurn(), Behavior::stepResult); }
                    catch (Uncertain e) { e.addSuppressed(failure); throw e; }
                    catch (RuntimeException e) { failure.addSuppressed(e); }
                    throw failure;
                } finally { turn.active = false; }
                return change(bridge, obj("finish", turn.scope), turn.input.claimTurn(), Behavior::stepResult);
            });
        }
    }

    public static final class Turn {
        private final Bridge bridge;
        private final Thread thread = Thread.currentThread();
        private final JsonObject scope;
        private final Binding binding;
        private final Input input;
        private volatile boolean active = true;
        private Turn(Bridge bridge, Binding binding, JsonObject ready) {
            this.bridge = bridge;
            this.binding = binding;
            scope = ready.getAsJsonObject("scope");
            var source = ready.getAsJsonObject("source");
            var operation = operation(source.get("operation"));
            if (unhex(scope.get("handle"), 16).length != 16 || digestHex(scope.get("declaration")).size() != 32
                    || !zero(scope.get("principal")).equals(BigInteger.valueOf(binding.principal()))
                    || !wide(scope.get("generation")).equals(binding.generation()) || !source.get("target").equals(binding.inbox())
                    || !operation.scope().equals(binding.connection().scope())) throw incompatible("behavior-input");
            if (wide(ready.get("claim_turn")).compareTo(wide(scope.get("turn"))) > 0) throw incompatible("behavior-claim-turn");
            input = new Input(Logical.variant(Kind.class, ready.get("kind")), binary(ready.get("input")),
                    zero(ready.get("correlation")), wide(ready.get("claim_turn")), operation,
                    number(source.get("ordinal"), 0), Partition.decode(source.get("target")), optional(ready.get("origin"), Behavior::origin));
        }
        public Input input() { return input; }
        private JsonObject work(String kind, JsonElement args) {
            if (!active) throw new TransitException(TransitException.Kind.TURN_EXPIRED, "behavior-turn");
            if (thread != Thread.currentThread()) throw new TransitException(TransitException.Kind.BUSY, "behavior-thread");
            return Behavior.call(bridge, obj("apply", obj("scope", scope, "work", obj(kind, args))), false);
        }
        public Optional<Bytes> get(Bytes key) { return optional(result(work("get", binary(key)), "value"), Behavior::binary); }
        public void put(Bytes key, Bytes value) { done(work("put", obj("key", binary(key), "value", binary(value)))); }
        public void delete(Bytes key) { done(work("delete", binary(key))); }
        public void journal(Bytes bytes) { done(work("journal", binary(bytes))); }
        public void freezeRequest(Capture.Declaration capture) { done(work("freeze_request", capture.wire())); }
        public Capture.PreparationFailure completePreparation(Capture.Declaration capture) {
            return Capture.PreparationFailure.read(result(work("complete_preparation", capture.wire()), "not_dispatched"), capture);
        }
        public Capture.Outcome completeCaller(Capture.Declaration capture) {
            return Capture.Outcome.decode(work("complete_caller", capture.wire()));
        }
        public void emit(Bytes bytes) { done(work("emit", binary(bytes))); }
        public void table(String sql, List<Optional<Parameter>> parameters) {
            if (parameters.size() > 128) throw new IllegalArgumentException("Too many Table parameters");
            var values = new JsonArray();
            parameters.forEach(p -> values.add(p.map(v -> obj("type", Logical.typeWire(v.type()), "atom", Logical.atomWire(v.atom()))).orElse(null)));
            done(work("table", obj("sql", text(sql, 65536), "parameters", values)));
        }
        public Optional<List<RowCell>> readTable(List<RowCell> key) {
            if (key.isEmpty() || key.size() > 128) throw new IllegalArgumentException("Invalid Table key");
            var fields = new JsonArray();
            key.forEach(k -> fields.add(obj("field", Logical.fieldWire(k.field()), "cell", Logical.cellWire(k.cell()))));
            return optional(result(work("read_table", fields), "row"), row -> row.getAsJsonArray().asList().stream()
                .map(c -> new RowCell(Logical.fieldFromWire(object(c).get("field")), Logical.cellFromWire(object(c).get("cell")))).toList());
        }
        public Optional<DocumentChanges.Head> documentHead(Bytes id) {
            var partition = binding.original.getAsJsonObject("actor").get("document");
            if (partition.isJsonNull()) throw new IllegalArgumentException("Actor has no Document partition");
            return optional(result(work("document_head", json(DocumentChanges.id(id))), "document_head"),
                    v -> new DocumentChanges.Head(id, object(partition), v));
        }
        public void changeDocument(DocumentChanges.Proposal proposal) { done(work("document_change", proposal.wire())); }
        public void deleteDocument(DocumentChanges.Head head) { done(work("document_delete", head.liveCut())); }
        private JsonObject message(Binding peer, Bytes body) {
            return obj("inbox", peer.inbox(), "pid", peer.pid().toString(), "payload", binary(body));
        }
        public void cast(Binding peer, Bytes body) { done(work("cast", message(peer, body))); }
        public BigInteger call(Binding peer, Bytes body, Optional<BigInteger> deadline, Optional<BigInteger> observer) {
            return wide(result(work("call", obj("message", message(peer, body),
                "deadline_ms", deadline.map(v -> Catalog.positive(v).toString()).orElse(null),
                "observer", observer.map(v -> Catalog.positive(v).toString()).orElse(null))), "correlation"));
        }
        public void reply(Binding peer, Bytes body) { done(work("reply", obj("inbox", peer.inbox(), "payload", binary(body)))); }
        public Optional<Wait> waiting(BigInteger correlation) {
            return optional(result(work("waiting", json(Catalog.positive(correlation).toString())), "waiting"), raw -> {
                var wait = object(raw);
                Catalog.definition(string(wait.get("definition")));
                if (number(wait.get("version"), 1) != 1) throw incompatible("behavior-wait-version");
                return new Wait(Logical.variant(WaitPhase.class, wait.get("phase")), wide(wait.get("target_pid")),
                    Partition.decode(wait.get("target_inbox")), optional(wait.get("deadline_ms"), CatalogValues::wide),
                    optional(wait.get("observer"), CatalogValues::wide), wide(wait.get("created_turn")), zero(wait.get("resolution_turn")));
            });
        }
        public void cancelWait(BigInteger correlation) { done(work("cancel_wait", json(Catalog.positive(correlation).toString()))); }
    }
}
