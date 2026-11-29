import io.transit.client.*;
import io.transit.sdk.station.*;
import java.io.*;
import java.math.BigInteger;
import java.net.URI;
import java.nio.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.CompletionException;

public final class CaptureHost {
    private CaptureHost() {}
    private static String base;
    private static Path file(String suffix) { return Path.of(base + "." + suffix); }
    private static Bytes read(String suffix) throws IOException { return new Bytes(Files.readAllBytes(file(suffix))); }
    private static Bytes text(String value) { return new Bytes(value.getBytes(StandardCharsets.UTF_8)); }
    private static void rejected(Runnable operation) {
        try { operation.run(); }
        catch (CompletionException error) {
            if (error.getCause() instanceof TransitException cause && cause.kind() != TransitException.Kind.UNKNOWN_OUTCOME) return;
            throw error;
        }
        throw new AssertionError("Foreign capture evidence accepted");
    }
    private static List<Bytes> frames(Bytes data, int offset) {
        var input = ByteBuffer.wrap(data.copy()).order(ByteOrder.LITTLE_ENDIAN);
        input.position(offset);
        List<Bytes> result = new ArrayList<>();
        while (input.hasRemaining()) {
            int length = input.getInt();
            if (length < 0 || length > input.remaining()) throw new AssertionError("Invalid fixture frame");
            var message = new byte[length];
            input.get(message);
            result.add(new Bytes(message));
        }
        return result;
    }
    public static void main(String[] args) throws IOException {
        var phase = args[0];
        base = args[2];
        var binding = Behavior.Binding.restore(Files.readString(file("binding")));
        var capture = Capture.Declaration.restore(Files.readString(file("c-declaration")));
        boolean http = capture.protocol() == Capture.Protocol.HTTP;
        boolean replay = phase.equals("replay");
        long principal = replay ? Long.parseLong(args[6]) : binding.principal();
        assert !replay || principal != binding.principal();
        var resource = binding.connection().scope().resource();
        var config = new ClientConfig(URI.create(args[1]), ClientConfig.Profile.NATIVE_V1, 10000, null);
        var identity = new Credential(resource.realm(), principal, file(replay ? "c-reader-seed" : "seed"));
        int status = Integer.parseInt(Files.readString(file("status")).strip());
        try (var client = Catalog.Client.open(config, identity, binding.connection())) {
            if (phase.equals("attempts")) {
                client.createCapture(capture).join();
                client.configureCaptureAttempts(capture, 2).join();
                return;
            }
            if (phase.equals("followup")) {
                var child = Capture.Declaration.restore(Files.readString(file("child")));
                var route = Files.readString(file("c-route"));
                var trust = Optional.of(read("c-trust"));
                var before = new Capture.Request(capture, route, trust, read("metadata"), read("batch"));
                var next = new Capture.Request(child, route, trust, read("metadata"), read("batch"));
                var link = client.followupCapture(before, Capture.Reason.RETRY, next).join();
                assert link.ordinal() == 2 && link.parent().equals(link.root()) && !link.child().equals(link.root());
                assert client.followupCapture(before, Capture.Reason.RETRY, next).join().equals(link);
                return;
            }
            if (replay) {
                rejected(() -> client.openReplay(capture.replay(new Bytes(new byte[32])), Replay.Policy.CAPTURED).join());
                var reference = Replay.Reference.restore(capture.replay(read("c-chain")).save());
                try (var reader = client.openReplay(reference, Replay.Policy.CAPTURED).join()) {
                    var expected = frames(read("expected"), 0);
                    var all = new ByteArrayOutputStream();
                    for (var message : expected) all.writeBytes(message.copy());
                    var body = new ByteArrayOutputStream();
                    int messages = 0;
                    for (long ordinal = 0; ordinal < reader.coverage().members(); ordinal++) {
                        var member = (Replay.Member)reader.read().join();
                        assert member.ordinal() == ordinal && member.protocol() == capture.protocol();
                        if (http && member.kind().equals("request_head"))
                            assert new String(member.bytes().copy(), StandardCharsets.UTF_8).contains("{{secrets.peer@1}}");
                        if (member.kind().equals("response_body")) body.writeBytes(member.bytes().copy());
                        if (member.kind().equals("response_message")) messages++;
                    }
                    var terminal = (Replay.Completion)reader.read().join();
                    assert terminal.protocol() == capture.protocol() && terminal.status() == status;
                    assert terminal.coverage().equals(reader.coverage()) && reader.completion().orElseThrow().equals(terminal);
                    assert messages == (http ? 0 : expected.size()) && Arrays.equals(body.toByteArray(), all.toByteArray());
                    rejected(() -> reader.read().join());
                }
                return;
            }
            boolean prepare = phase.equals("prepare");
            assert prepare || phase.equals("complete");
            if (prepare) {
                Bytes encoded, data;
                if (http) {
                    var header = new Http.Header("Authorization", List.of(new Http.Literal("Bearer "), new Http.SecretRef("peer", BigInteger.ONE)));
                    var template = new Http.Request(Http.Method.POST, List.of(new Http.Literal("/committed")), List.of(header));
                    var body = read("c-body");
                    var prepared = Http.prepare(resource, new BigInteger(args[3]), template, body.copy(),
                        new Http.Options(new BigInteger(args[4]), Long.parseLong(args[5]), 1));
                    assert prepared.body().equals(body);
                    encoded = prepared.metadata();
                    data = prepared.body();
                } else {
                    var method = new Grpc.Method(Files.readString(file("c-method")), Grpc.Shape.UNARY, read("c-descriptor"));
                    var metadata = List.of(new Grpc.Metadata("authorization", new Grpc.SecretRef("peer", BigInteger.ONE)),
                        new Grpc.Metadata("x-original-bin", new Grpc.Literal(new Bytes(new byte[]{0, -1, -128}))));
                    var batch = read("batch");
                    var prepared = Grpc.prepare(resource, new BigInteger(args[3]), new Grpc.Request(method, metadata), frames(batch, 8),
                        new Grpc.Options(new BigInteger(args[4]), Long.parseLong(args[5]), 1));
                    assert prepared.batch().equals(batch);
                    encoded = prepared.metadata();
                    data = prepared.batch();
                }
                assert encoded.equals(read("metadata"));
                var route = Files.readString(file("c-route"));
                var request = new Capture.Request(capture, route, Optional.of(read("c-trust")), encoded, data);
                var wrong = new Capture.Request(capture, route, Optional.of(new Bytes(new byte[32])), encoded, data);
                client.createCapture(capture).join();
                rejected(() -> client.prepareCaptureMember(wrong, 0).join());
                Bytes digest = null;
                boolean last = false;
                for (long ordinal = 0; ordinal < capture.maxMembers(); ordinal++) {
                    var receipt = client.prepareCaptureMember(request, ordinal).join();
                    assert receipt.ordinal() == ordinal && receipt.equals(client.prepareCaptureMember(request, ordinal).join());
                    if (digest == null) digest = receipt.declaration();
                    assert digest.equals(receipt.declaration());
                    if (receipt.last()) { last = true; break; }
                }
                assert last;
            }
            Bytes chain = prepare ? null : read("c-chain");
            var session = client.bindBehavior(binding).join();
            var step = Behavior.Step.RECOVERING;
            for (int i = 0; i < 16 && step == Behavior.Step.RECOVERING; i++) {
                step = session.step(Behavior.Policy.STOP, turn -> {
                    if (prepare) {
                        if (http) {
                            byte[] value = new byte[1024];
                            Arrays.fill(value, (byte)255);
                            for (String key : List.of("one", "two", "three", "four", "five")) turn.put(text(key), new Bytes(value));
                        }
                        turn.freezeRequest(capture);
                        turn.journal(new Bytes("capture request".getBytes(StandardCharsets.UTF_8)));
                    } else {
                        var outcome = turn.completeCaller(capture);
                        if (http) turn.put(text("http-result"), text("observed"));
                        assert outcome.disposition() == Capture.Disposition.OBSERVED && outcome.effect().isPresent()
                            && outcome.attempt().isPresent() && outcome.coverage().members() > 0
                            && outcome.terminal().orElseThrow().code() == status + (http ? 0 : 1) && outcome.coverage().chain().equals(chain);
                    }
                }).join();
            }
            assert step == Behavior.Step.COMMITTED;
        }
    }
}
