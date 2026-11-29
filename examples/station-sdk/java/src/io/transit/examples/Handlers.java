package io.transit.examples;

import io.transit.sdk.station.Behavior;
import io.transit.sdk.station.Bytes;
import io.transit.sdk.station.Logical;
import java.math.BigInteger;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.Optional;
import static io.transit.examples.Messages.*;

public final class Handlers {
    private Handlers() {}

    private static Bytes key(String name) { return new Bytes(name.getBytes(StandardCharsets.UTF_8)); }

    private static Optional<BigInteger> load(Behavior.Turn turn, String name) {
        return turn.get(key(name)).map(value -> Codecs.U64.decode(value.copy()));
    }

    private static void save(Behavior.Turn turn, String name, BigInteger value) {
        turn.put(key(name), new Bytes(Codecs.U64.encode(value)));
    }

    private static boolean fromPeer(Behavior.Input input, Behavior.Binding peer) {
        return input.origin().orElse(null) instanceof Behavior.Actor actor
            && actor.pid().equals(peer.pid())
            && actor.realm().equals(BigInteger.valueOf(peer.connection().scope().resource().realm()))
            && actor.principal().equals(BigInteger.valueOf(peer.principal()));
    }

    public static void counter(Behavior.Turn turn, Behavior.Binding peer) {
        var input = turn.input();
        var message = Codecs.COUNTER.decode(input.body().copy());
        var total = load(turn, "total").orElse(BigInteger.ZERO);
        if (input.kind() == Behavior.Kind.CAST && message instanceof Add add) {
            save(turn, "total", u64(total.add(add.value())));
        } else if (input.kind() == Behavior.Kind.CALL && message instanceof Read && fromPeer(input, peer)) {
            turn.reply(peer, new Bytes(Codecs.REPLY.encode(new Total(total))));
        } else {
            throw new IllegalArgumentException("Unexpected counter input or caller");
        }
    }

    public static void requester(Behavior.Turn turn, Behavior.Binding peer) {
        var input = turn.input();
        var message = Codecs.REQUESTER.decode(input.body().copy());
        var request = load(turn, "request");
        if (input.kind() == Behavior.Kind.CAST && message instanceof Start && request.isEmpty()) {
            var correlation = turn.call(peer, new Bytes(Codecs.COUNTER.encode(new Read())), Optional.empty(), Optional.empty());
            save(turn, "request", correlation);
        } else if (input.kind() == Behavior.Kind.REPLY && message instanceof Total total
                && request.filter(input.correlation()::equals).isPresent() && fromPeer(input, peer)) {
            save(turn, "observed", total.value());
        } else {
            throw new IllegalArgumentException("Unexpected requester input, correlation or responder");
        }
    }

    private static Optional<Behavior.Parameter> integer(Long value) {
        return Optional.ofNullable(value).map(v -> new Behavior.Parameter(Logical.Scalar.INT64, new Logical.Signed(BigInteger.valueOf(v))));
    }

    public static void table(Behavior.Turn turn, Behavior.Binding binding) {
        var input = turn.input();
        if (input.kind() != Behavior.Kind.CAST) throw new IllegalArgumentException("Expected a Table mutation cast");
        String name = "\"" + binding.tableName().replace("\"", "\"\"") + "\"";
        switch (Codecs.QUERY_SERVICE.decode(input.body().copy())) {
            case Insert i -> turn.table("INSERT INTO " + name + " (id,value) VALUES ($1,$2)", List.of(integer(i.key()), integer(i.value())));
            case Update u -> turn.table("UPDATE " + name + " SET value=$2 WHERE id=$1", List.of(integer(u.key()), integer(u.value())));
            case Delete d -> turn.table("DELETE FROM " + name + " WHERE id=$1", List.of(integer(d.key())));
            default -> throw new IllegalArgumentException("Unexpected Table mutation");
        }
    }
}
