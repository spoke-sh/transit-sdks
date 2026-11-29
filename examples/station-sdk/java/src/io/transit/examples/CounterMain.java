package io.transit.examples;

import io.transit.client.ClientConfig;
import io.transit.client.Credential;
import io.transit.sdk.station.Behavior;
import io.transit.sdk.station.Catalog;
import java.io.IOException;
import java.math.BigInteger;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.concurrent.atomic.AtomicReference;
import java.util.function.Consumer;

/** Runs the installed application's signed service, requester or Table actor. */
public final class CounterMain {
    private CounterMain() {}

    private static Behavior.Binding binding(String path) throws IOException {
        try (var stream = Files.newInputStream(Path.of(path))) {
            var bytes = stream.readNBytes(65537);
            if (bytes.length == 0 || bytes.length > 65536) throw new IllegalArgumentException("Invalid saved binding size");
            return Behavior.Binding.restore(StandardCharsets.UTF_8.newDecoder().decode(java.nio.ByteBuffer.wrap(bytes)).toString());
        }
    }

    public static void main(String[] args) throws IOException {
        if (args.length < 6 || args.length > 7) throw new IllegalArgumentException("Expected URL service|requester|table SEED_FILE BINDING PEER_BINDING COMMITS [TIMEOUT_MS]");
        var actor = binding(args[3]);
        var peer = binding(args[4]);
        Consumer<Behavior.Turn> handler = switch (args[1]) {
            case "service" -> turn -> Handlers.counter(turn, peer);
            case "requester" -> turn -> Handlers.requester(turn, peer);
            case "table" -> turn -> Handlers.table(turn, actor);
            default -> throw new IllegalArgumentException("Unknown actor role");
        };
        int remaining = Integer.parseInt(args[5]);
        if (remaining < 1) throw new IllegalArgumentException("Expected a positive commit count");
        var endpoint = URI.create(args[0]);
        var config = args.length == 7
            ? new ClientConfig(endpoint, ClientConfig.Profile.NATIVE_V1, Integer.parseInt(args[6]), null)
            : new ClientConfig(endpoint, ClientConfig.Profile.NATIVE_V1);
        var identity = new Credential(actor.connection().scope().resource().realm(), actor.principal(), Path.of(args[2]));
        try (var client = Catalog.Client.open(config, identity, actor.connection())) {
            var session = client.bindBehavior(actor).join();
            session.bootstrap().join();
            var claim = new AtomicReference<BigInteger>();
            while (remaining > 0) {
                var result = session.step(Behavior.Policy.STOP, turn -> {
                    claim.set(turn.input().claimTurn());
                    handler.accept(turn);
                }).join();
                if (result == Behavior.Step.RECOVERING) continue;
                if (result != Behavior.Step.COMMITTED) throw new IllegalStateException("Actor stopped with " + result);
                var accepted = claim.getAndSet(null);
                if (accepted != null) session.releaseInput(accepted).join();
                remaining--;
            }
        }
    }
}
