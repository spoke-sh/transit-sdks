import io.transit.client.ClientConfig;
import io.transit.client.Credential;
import io.transit.client.TransitException;
import io.transit.sdk.station.*;
import java.math.BigInteger;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicReference;

public final class BehaviorHost {
    private BehaviorHost() {}
    private static Bytes text(String s) { return new Bytes(s.getBytes(StandardCharsets.UTF_8)); }
    private static Bytes repeated(int length, int value) {
        byte[] data = new byte[length];
        Arrays.fill(data, (byte)value);
        return new Bytes(data);
    }
    private static void expect(TransitException.Kind kind, Runnable operation) {
        try { operation.run(); }
        catch (TransitException error) {
            if (error.kind() == kind) return;
            throw error;
        }
        throw new AssertionError("Expected " + kind);
    }

    public static void main(String[] args) throws Exception {
        var schedule = args[0];
        var actor = Behavior.Binding.restore(Files.readString(Path.of(args[3])));
        var binding = Behavior.Binding.restore(actor.save());
        assert actor.save().equals(binding.save());
        var config = new ClientConfig(URI.create(args[1]), ClientConfig.Profile.NATIVE_V1, 10000, null);
        var credential = new Credential(binding.connection().scope().resource().realm(), binding.principal(), Path.of(args[2]));
        byte[] body = new byte[schedule.equals("large") ? 1024 : 128];
        for (int i = 0; i < body.length; i++) body[i] = schedule.equals("large") ? (byte)255 : (byte)(i * 31 + 7);
        var expected = new Bytes(body);
        var retained = new AtomicReference<Behavior.Turn>();
        try (var client = Catalog.Client.open(config, credential, binding.connection())) {
            var session = client.bindBehavior(binding).join();
            assert session.inspect().join().completed().signum() == 0;
            boolean throwsInHandler = schedule.equals("stop") || schedule.equals("exception");
            boolean abort = throwsInHandler || schedule.equals("poison");
            var policy = schedule.equals("stop") ? Behavior.Policy.STOP : Behavior.Policy.BLOCK_INPUT;
            var result = Behavior.Step.RECOVERING;
            for (int i = 0; i < 16 && result == Behavior.Step.RECOVERING; i++) {
                var pending = session.step(policy, turn -> {
                    if (!retained.compareAndSet(null, turn)) throw new AssertionError("Repeated handler");
                    assert turn.input().kind() == Behavior.Kind.CAST && turn.input().body().equals(expected);
                    CompletableFuture.runAsync(() -> expect(TransitException.Kind.BUSY,
                        () -> turn.put(text("detached"), expected))).orTimeout(5, TimeUnit.SECONDS).join();
                    assert turn.get(text("detached")).isEmpty() && turn.get(text("value")).isEmpty();
                    var keys = schedule.equals("large") ? List.of("value", "two", "three", "four", "five", "six") : List.of("value");
                    for (var key : keys) turn.put(text(key), expected);
                    assert turn.get(text("value")).orElseThrow().equals(expected);
                    if (schedule.equals("dispatch")) Runtime.getRuntime().halt(86);
                    var type = Logical.Scalar.INT64;
                    var atom = new Logical.Signed(BigInteger.valueOf(42));
                    var key = List.of(new Behavior.RowCell(new Logical.Field("id", type), new Logical.Present(atom)));
                    assert turn.readTable(key).isEmpty();
                    turn.table("INSERT INTO " + binding.tableName() + " (id) VALUES ($1)", List.of(Optional.of(new Behavior.Parameter(type, atom))));
                    assert turn.readTable(key).orElseThrow().equals(key);
                    if (schedule.equals("decision") || schedule.equals("exception")) {
                        for (int value : List.of(13, 14)) {
                            var document = repeated(16, value);
                            assert turn.documentHead(document).isEmpty();
                            var edit = new DocumentChanges.FieldEdit(DocumentChanges.Dot.ROOT, "status", List.of(),
                                    Optional.of(new DocumentChanges.StringValue("handled")));
                            var change = new DocumentChanges.Causal(repeated(16, 42), BigInteger.ONE, List.of(edit));
                            turn.changeDocument(new DocumentChanges.Proposal(document, BigInteger.ONE, BigInteger.ZERO, 65536, change));
                            var head = turn.documentHead(document).orElseThrow();
                            assert head.document().equals(document) && head.revision().equals(BigInteger.ONE) && head.deletedRevision().isEmpty();
                            if (value == 14) {
                                turn.deleteDocument(head);
                                assert turn.documentHead(document).orElseThrow().deletedRevision().orElseThrow().equals(BigInteger.TWO);
                            }
                        }
                    }
                    turn.journal(text("handled"));
                    turn.emit(expected);
                    if (throwsInHandler) throw new IllegalStateException("deliberate callback failure");
                    if (schedule.equals("poison")) {
                        try { turn.get(repeated(1025, 1)); throw new AssertionError("Oversized key accepted"); }
                        catch (TransitException error) { assert "TablePayloadTooLarge".equals(error.code()) : error; }
                    }
                });
                try { result = pending.join(); }
                catch (CompletionException error) {
                    if (!throwsInHandler) throw error;
                    Throwable failure = error.getCause();
                    if (schedule.equals("stop") && failure instanceof Behavior.Uncertain uncertain) {
                        assert uncertain.binding().save().equals(binding.save());
                        assert uncertain.claimTurn().orElseThrow().equals(retained.get().input().claimTurn());
                        assert uncertain.getSuppressed().length == 1;
                        failure = uncertain.getSuppressed()[0];
                    }
                    if (!(failure instanceof IllegalStateException) || !"deliberate callback failure".equals(failure.getMessage())) throw error;
                    break;
                }
            }
            var observed = session.inspect().join();
            if (abort) {
                assert observed.completed().signum() == 0;
                if (schedule.equals("poison")) assert result == Behavior.Step.BLOCKED && observed.blocked();
                if (schedule.equals("exception")) assert observed.blocked();
                if (schedule.equals("stop")) assert observed.pending().isPresent();
            } else {
                assert result == Behavior.Step.COMMITTED && observed.completed().equals(BigInteger.ONE);
            }
            if (schedule.equals("large")) {
                var original = retained.get().input().claimTurn();
                var receipt = session.releaseInput(original).join();
                assert session.releaseInput(original).join().equals(receipt);
            }
            expect(TransitException.Kind.TURN_EXPIRED, () -> retained.get().put(text("late"), expected));
        }
    }
}
