import io.transit.client.*;
import io.transit.sdk.station.*;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.CompletionException;

public final class PreparationHost {
    private PreparationHost() {}
    private static Bytes bytes(String s) { return new Bytes(s.getBytes(StandardCharsets.UTF_8)); }
    public static void main(String[] args) throws Exception {
        String phase = args[0], base = args[2];
        var binding = Behavior.Binding.restore(Files.readString(Path.of(base + ".binding")));
        var config = new ClientConfig(URI.create(args[1]), ClientConfig.Profile.NATIVE_V1, 30000, null);
        var credential = new Credential(binding.connection().scope().resource().realm(),binding.principal(),Path.of(base+".seed"));
        try (var client = Catalog.Client.open(config,credential,binding.connection())) {
            var originals = new LinkedHashMap<Capture.Declaration,Capture.PreparationFailure>();
            for (String protocol : List.of("http","grpc")) {
                String prefix = base + "." + protocol + ".";
                var target = Capture.Declaration.restore(Files.readString(Path.of(prefix + "capture")));
                if (phase.equals("refuse")) {
                    client.createCapture(target).join();
                    assert client.preparationFailure(target).join().isEmpty();
                    var request = new Capture.Request(target,Files.readString(Path.of(prefix + "route")),Optional.empty(),
                        new Bytes(Files.readAllBytes(Path.of(prefix+"metadata"))),new Bytes(Files.readAllBytes(Path.of(prefix+"data"))));
                    for (int i=0;i<2;++i) {
                        try { client.prepareCaptureMember(request,0).join(); throw new AssertionError("Expected refusal"); }
                        catch (CompletionException e) {
                            if (!(e.getCause() instanceof Capture.PreparationRefused failure)) throw e;
                            assert client.preparationFailure(target).join().orElseThrow().equals(failure.failure());
                        }
                    }
                }
                var failure = client.preparationFailure(target).join().orElseThrow();
                assert failure.diagnostic().get("cause").getAsString().equals(protocol.equals("http") ? "InvalidHttpRequest" : "InvalidGrpcBatch");
                originals.put(target,failure);
            }
            if (phase.equals("complete")) {
                var session = client.bindBehavior(binding).join();
                var step = Behavior.Step.RECOVERING;
                for (int i=0;i<16 && step==Behavior.Step.RECOVERING;i++) {
                    step=session.step(Behavior.Policy.STOP,turn -> {
                        for (var entry : originals.entrySet()) {
                            var failure=turn.completePreparation(entry.getKey());
                            assert failure.equals(entry.getValue());
                        }
                        turn.put(bytes("handled"),bytes("not_dispatched"));
                    }).join();
                }
                assert step==Behavior.Step.COMMITTED;
            }
        }
    }
}
