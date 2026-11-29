package io.transit.sdk.station;

import com.google.gson.*;
import java.math.BigInteger;
import java.util.*;
import java.util.function.Function;
import static io.transit.client.internal.Values.*;

/** Typed inputs to the shared causal and ordered Document encoders. */
public final class DocumentChanges {
    private DocumentChanges() {}
    static String id(Bytes id) {
        if (id.size() != 16 || id.equals(Dot.ROOT.replica())) throw new IllegalArgumentException("Expected a nonzero Document ID");
        return Catalog.hex(id);
    }
    private static long ordinal(long value) {
        if (value < 0 || value > 0xffffffffL) throw new IllegalArgumentException("Invalid Document ordinal");
        return value;
    }
    private static <T> JsonArray array(List<T> items, Function<T, JsonElement> wire) {
        var result = new JsonArray();
        items.forEach(v -> result.add(wire.apply(v)));
        return result;
    }
    public record Dot(Bytes replica, BigInteger sequence, int index) {
        public static final Dot ROOT = new Dot(new Bytes(new byte[16]), BigInteger.ZERO, 0);
        public Dot {
            if (replica.size() != 16 || index < 0 || index > 65535) throw new IllegalArgumentException("Invalid Document dot");
            u64(sequence);
        }
        JsonObject wire() { return obj("replica", Catalog.hex(replica), "sequence", sequence.toString(), "ordinal", index); }
    }
    public sealed interface Scalar permits Container, Flag, Signed, Unsigned, FloatValue, StringValue, Binary {}
    public enum Container implements Scalar { NULL_VALUE, MAP, LIST, TEXT }
    public record Flag(boolean value) implements Scalar {}
    public record Signed(long value) implements Scalar {}
    public record Unsigned(BigInteger value) implements Scalar { public Unsigned { u64(value); } }
    public record FloatValue(double value) implements Scalar {
        public FloatValue { if (!Double.isFinite(value)) throw new IllegalArgumentException("Nonfinite Document number"); }
    }
    public record StringValue(String value) implements Scalar { public StringValue { text(value, 65536); } }
    public record Binary(Bytes value) implements Scalar { public Binary { Objects.requireNonNull(value); } }
    private static JsonObject scalar(Scalar value) {
        return switch (value) {
            case Container v -> obj(Logical.tag(v), obj());
            case Flag v -> obj("boolean", v.value());
            case Signed v -> obj("signed", Long.toString(v.value()));
            case Unsigned v -> obj("unsigned", v.value().toString());
            case FloatValue v -> obj("float", v.value());
            case StringValue v -> obj("string", v.value());
            case Binary v -> obj("binary", Behavior.binary(v.value()));
        };
    }
    public sealed interface Edit permits FieldEdit, Insert, SetElement, Erase {}
    public record FieldEdit(Dot object, String field, List<Dot> observed, Optional<Scalar> value) implements Edit {
        public FieldEdit { Objects.requireNonNull(object); text(field, 65536); observed = List.copyOf(observed); Objects.requireNonNull(value); }
    }
    public record Insert(Dot object, Dot anchor, long offset, Scalar value) implements Edit {
        public Insert { Objects.requireNonNull(object); Objects.requireNonNull(anchor); ordinal(offset); Objects.requireNonNull(value); }
    }
    public record SetElement(Dot object, Dot element, List<Dot> observed, Scalar value) implements Edit {
        public SetElement { Objects.requireNonNull(object); Objects.requireNonNull(element); observed = List.copyOf(observed); Objects.requireNonNull(value); }
    }
    public record Erase(Dot object, Dot span, long start, long end) implements Edit {
        public Erase {
            Objects.requireNonNull(object); Objects.requireNonNull(span);
            if (ordinal(start) >= ordinal(end)) throw new IllegalArgumentException("Invalid erase range");
        }
    }
    private static JsonObject edit(Edit edit) {
        return switch (edit) {
            case FieldEdit f -> obj("object", f.object().wire(), "field", f.field(), "observed", array(f.observed(), Dot::wire),
                    "value", f.value().map(DocumentChanges::scalar).orElse(null));
            case Insert v -> obj("object", v.object().wire(), "field", "", "observed", new JsonArray(),
                    "sequence", obj("insert", obj("span", v.anchor().wire(), "offset", v.offset())), "value", scalar(v.value()));
            case SetElement v -> obj("object", v.object().wire(), "field", "", "observed", array(v.observed(), Dot::wire),
                    "sequence", obj("set", v.element().wire()), "value", scalar(v.value()));
            case Erase v -> obj("object", v.object().wire(), "field", "", "observed", new JsonArray(),
                    "sequence", obj("erase", obj("span", v.span().wire(), "start", v.start(), "end", v.end())), "value", null);
        };
    }
    public sealed interface Change permits Causal, Ordered {}
    public record Causal(Bytes replica, BigInteger sequence, List<Edit> edits) implements Change {
        public Causal { id(replica); Catalog.positive(sequence); edits = List.copyOf(edits); }
    }
    public record Span(BigInteger part, BigInteger start, BigInteger end) {
        public Span {
            Catalog.positive(part);
            if (u64(start).compareTo(u64(end)) > 0) throw new IllegalArgumentException("Invalid Document span");
        }
        JsonObject wire() { return obj("part", part.toString(), "start", start.toString(), "end", end.toString()); }
    }
    public record Part(BigInteger id, Bytes content) {
        public Part { Catalog.positive(id); Objects.requireNonNull(content); }
        JsonObject wire() { return obj("id", id.toString(), "content", Behavior.binary(content)); }
    }
    public enum NodeKind { MAP, LIST, ELEMENT, ATTRIBUTE, STRING, BINARY, NUMBER, BOOLEAN, SIGNED, UNSIGNED,
                           FLOAT, NULL_VALUE, MISSING, TYPE_ERROR, CONFLICT, TEXT, COMMENT, PROCESSING_INSTRUCTION }
    public record Node(long depth, NodeKind kind, String name, Bytes value, Optional<Span> span) {
        public Node { ordinal(depth); Objects.requireNonNull(kind); text(name, 65536); Objects.requireNonNull(value); Objects.requireNonNull(span); }
        JsonObject wire() { return obj("depth", depth, "kind", Logical.tag(kind), "name", name, "value", Behavior.binary(value),
                                      "span", span.map(Span::wire).orElse(null)); }
    }
    public record Ordered(List<Long> path, List<Part> parts, List<Node> nodes) implements Change {
        public Ordered { path = List.copyOf(path); path.forEach(DocumentChanges::ordinal); parts = List.copyOf(parts); nodes = List.copyOf(nodes); }
    }
    public record Proposal(Bytes document, BigInteger mergeEpoch, BigInteger baseRevision, int byteLimit, Change change) {
        public Proposal {
            id(document); Catalog.positive(mergeEpoch); u64(baseRevision); Objects.requireNonNull(change);
            if (byteLimit < 1 || byteLimit > 65536) throw new IllegalArgumentException("Invalid Document change budget");
        }
        JsonObject wire() {
            var work = switch (change) {
                case Causal c -> obj("causal", obj("replica", id(c.replica()), "sequence", c.sequence().toString(),
                                                  "edits", array(c.edits(), DocumentChanges::edit)));
                case Ordered o -> obj("ordered", obj("path", array(o.path(), JsonPrimitive::new), "parts", array(o.parts(), Part::wire),
                                                     "nodes", array(o.nodes(), Node::wire)));
            };
            return obj("definition", Catalog.DEFINITION, "document", id(document), "merge_epoch", mergeEpoch.toString(),
                       "base_revision", baseRevision.toString(), "byte_limit", byteLimit, "change", work);
        }
    }

    public static final class Head {
        private final JsonObject cut;
        private final Bytes document;
        private final BigInteger revision, deleted;
        Head(Bytes id, JsonObject partition, JsonElement value) {
            var head = object(value);
            boolean live = head.has("live");
            var v = object(CatalogValues.result(head, live ? "live" : "deleted"));
            cut = v.getAsJsonObject(live ? "cut" : "previous");
            var target = cut.getAsJsonObject("target");
            var actual = target.getAsJsonObject("partition");
            Catalog.definition(string(actual.get("definition")));
            var basis = CatalogValues.interpretation(actual.get("interpretation"));
            var expected = CatalogValues.interpretation(partition.get("interpretation"));
            document = new Bytes(unhex(target.get("document"), 16));
            revision = CatalogValues.wide(cut.get("accepted_revision"));
            var pos = CatalogValues.position(cut.get("accepted"));
            if (!id.equals(document) || !basis.object().equals(expected.object())
                    || !actual.get("partition").equals(partition.get("partition")) || basis.revision().compareTo(expected.revision()) > 0
                    || (basis.revision().equals(expected.revision()) && !basis.equals(expected))
                    || CatalogValues.wide(cut.get("retained_from")).compareTo(revision) > 0 || pos.nextLsn().signum() == 0)
                throw incompatible("behavior-document-head");
            deleted = live ? null : CatalogValues.wide(v.get("deleted_revision"));
            if (deleted != null) {
                var deletion = CatalogValues.position(v.get("accepted"));
                if (!deleted.equals(revision.add(BigInteger.ONE)) || !pos.partition().equals(deletion.partition())
                        || deletion.nextLsn().compareTo(pos.nextLsn()) <= 0) throw incompatible("behavior-document-deletion");
            }
        }
        public Bytes document() { return document; }
        public BigInteger revision() { return revision; }
        public Optional<BigInteger> deletedRevision() { return Optional.ofNullable(deleted); }
        JsonObject liveCut() {
            if (deleted != null) throw new IllegalArgumentException("Expected a live Document cut");
            return cut;
        }
    }
}
