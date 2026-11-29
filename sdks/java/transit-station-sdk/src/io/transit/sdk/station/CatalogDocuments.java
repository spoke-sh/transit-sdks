package io.transit.sdk.station;

import com.google.gson.*;
import static io.transit.client.internal.Values.*;
import static io.transit.sdk.station.Catalog.*;
import static io.transit.sdk.station.CatalogValues.*;
import java.math.BigInteger;
import java.util.*;

/** Owned values for signed, partitioned Document declarations. */
public final class CatalogDocuments {
    private CatalogDocuments() {}
    public enum Profile { VERSIONED, CAUSAL_CRDT }
    public enum TextCollation { UTF8_BINARY, ASCII_CI, EBCDIC_CP037 }
    public enum Representation { TREE, SQL_ROW }
    public enum Phase { ADMITTED, INITIALIZING, COMPLETE, REJECTED, CANCELLED }
    public enum Reason { NONE, NAME_CONFLICT, OBJECT_CONFLICT, STALE_DEFINITION, DEPENDENCY }
    public enum Command { ADMIT, INSPECT, EXECUTE, CANCEL }

    private static long bounded(long n, long maximum) {
        if (n < 1 || n > maximum) throw new IllegalArgumentException("Document budget out of bounds");
        return n;
    }
    public record Policy(long partitions, Optional<BigInteger> keyColumn, Profile profile, int frequentPathThreshold,
                         int maxShreddedColumns, TextCollation defaultCollation, Optional<BigInteger> maxAgeMs,
                         Optional<BigInteger> mergeWindowRevisions, Representation representation) {
        public Policy {
            u32(partitions);
            keyColumn.ifPresent(Catalog::positive);
            Objects.requireNonNull(profile);
            Objects.requireNonNull(representation);
            bounded(frequentPathThreshold, 4096);
            bounded(maxShreddedColumns, 256);
            Objects.requireNonNull(defaultCollation);
            maxAgeMs.ifPresent(Catalog::positive);
            mergeWindowRevisions.ifPresent(Catalog::positive);
        }
        JsonObject wire() {
            return obj("partitioning", obj("count", partitions, "key_column", keyColumn.map(BigInteger::toString).orElse(null), "hash", "sha256_64"),
                "representation", Logical.tag(representation), "profile", Logical.tag(profile), "shredding", obj("frequent_path_threshold", frequentPathThreshold, "max_shredded_columns",
                maxShreddedColumns, "default_collation", Logical.tag(defaultCollation)), "retention", obj("max_age_ms", maxAgeMs.map(BigInteger::toString).orElse(null),
                "merge_window_revisions", mergeWindowRevisions.map(BigInteger::toString).orElse(null)));
        }
        static Policy parse(JsonElement raw) {
            var v = object(raw);
            var p = v.getAsJsonObject("partitioning");
            var s = v.getAsJsonObject("shredding");
            var r = v.getAsJsonObject("retention");
            Policy value = new Policy(number(p.get("count"), 1), optional(p.get("key_column"), CatalogValues::wide),
                Logical.variant(Profile.class, v.get("profile")), Math.toIntExact(number(s.get("frequent_path_threshold"), 1)),
                Math.toIntExact(number(s.get("max_shredded_columns"), 1)), Logical.variant(TextCollation.class, s.get("default_collation")),
                optional(r.get("max_age_ms"), CatalogValues::wide), optional(r.get("merge_window_revisions"), CatalogValues::wide), Logical.variant(Representation.class, v.get("representation")));
            if (!value.wire().equals(raw)) throw incompatible("document-policy");
            return value;
        }
    }
    public record Limits(long changeBytes, int operationsPerChange, int pathDepth, long readSteps, long readBytes, int unresolvedConflicts) {
        public Limits {
            u32(changeBytes); bounded(operationsPerChange, 65535); bounded(pathDepth, 65535);
            u32(readSteps); u32(readBytes); bounded(unresolvedConflicts, 65535);
        }
        JsonObject wire() {
            return obj("change_bytes", changeBytes, "operations_per_change", operationsPerChange, "path_depth", pathDepth,
                       "read_steps", readSteps, "read_bytes", readBytes, "unresolved_conflicts", unresolvedConflicts);
        }
        static Limits parse(JsonElement raw) {
            var v = object(raw);
            return new Limits(number(v.get("change_bytes"), 1), Math.toIntExact(number(v.get("operations_per_change"), 1)),
                Math.toIntExact(number(v.get("path_depth"), 1)), number(v.get("read_steps"), 1), number(v.get("read_bytes"), 1),
                Math.toIntExact(number(v.get("unresolved_conflicts"), 1)));
        }
    }
    public sealed interface Change permits Create, Alter, Rename, Drop {}
    public record Create(long owner, Schema schema, Policy policy, Limits limits) implements Change {
        public Create { counter(owner, 0); Objects.requireNonNull(schema); Objects.requireNonNull(policy); Objects.requireNonNull(limits); }
    }
    public record Alter(Interpretation expected, Policy policy, Limits limits) implements Change {
        public Alter { Objects.requireNonNull(expected); Objects.requireNonNull(policy); Objects.requireNonNull(limits); }
    }
    public record Rename(Interpretation expected, String name) implements Change {
        public Rename { Objects.requireNonNull(expected); Catalog.name(name); }
    }
    public record Drop(Interpretation expected) implements Change {
        public Drop { Objects.requireNonNull(expected); }
    }

    private static JsonObject basis(Interpretation expected) {
        return obj("object", expected.object().wire(), "revision", expected.revision().toString(), "digest", hex(expected.digest()));
    }
    static JsonObject action(Change change) {
        return switch (change) {
            case Create v -> obj("create", obj("owner", v.owner(), "schema", v.schema().wire(), "configuration", v.policy().wire(), "limits", v.limits().wire()));
            case Alter v -> obj("alter", obj("expected", basis(v.expected()), "configuration", v.policy().wire(), "limits", v.limits().wire()));
            case Rename v -> obj("rename", obj("expected", basis(v.expected()), "name", v.name()));
            case Drop v -> obj("drop", basis(v.expected()));
        };
    }

    public static final class Original extends Catalog.Saved implements Catalog.Recovery {
        private Original(JsonObject v) { super(v); }
        public static Original restore(String data) {
            var v = parseSaved(data);
            CatalogValues.action(obj("documents", obj("preview", v)));
            definition(string(v.get("definition")));
            var connection = v.getAsJsonObject("connection");
            var binding = v.getAsJsonObject("binding");
            checkBinding(binding, CatalogValues.connection(connection), number(connection.get("principal"), 0));
            String body = string(v.getAsJsonObject("original").get("base64"));
            if (!Set.of("create", "alter", "rename", "drop").contains(string(binding.get("action"))) ||
                !binding.get("expected_data").isJsonNull() || body.isEmpty() ||
                !Base64.getEncoder().encodeToString(Base64.getDecoder().decode(body)).equals(body))
                throw new IllegalArgumentException("Invalid saved Document declaration");
            return new Original(v);
        }
        void check(Connection connection, long principal) {
            if (!wire().get("connection").equals(connection.wire(principal))) throw new IllegalArgumentException("Foreign Document original");
        }
        static Original prepared(JsonElement value, Connection connection, long principal, Identity identity, JsonObject change) {
            Original original = restore(value.toString());
            original.check(connection, principal);
            var bind = original.wire().getAsJsonObject("binding");
            String tag = tag(change);
            var body = change.getAsJsonObject(tag);
            JsonElement expected = switch (tag) { case "create" -> JsonNull.INSTANCE; case "drop" -> body; default -> body.get("expected"); };
            var target = tag.equals("create") ? body.getAsJsonObject("schema").get("object") : object(expected).getAsJsonObject("object").get("object");
            if (!tag.equals(string(bind.get("action"))) || !expected.equals(bind.get("expected_definition")) ||
                !target.equals(bind.getAsJsonObject("target").get("object")) ||
                !identity.operation().equals(wide(bind.getAsJsonObject("identity").get("operation")))) throw incompatible("document-prepared-identity");
            return original;
        }
    }

    public record Declaration(long namespace, String name, long authorization, Interpretation interpretation, Policy policy,
                              Limits limits, boolean retired, BigInteger firstPartition) {
        static Declaration parse(JsonElement raw) {
            var v = object(raw);
            var stored = v.getAsJsonObject("stored");
            var seed = v.getAsJsonObject("seed");
            var d = stored.getAsJsonObject("declaration");
            var genesis = seed.getAsJsonObject("declaration");
            definition(string(d.get("definition"))); definition(string(genesis.get("definition")));
            var basis = CatalogValues.interpretation(d.get("interpretation"));
            var initial = CatalogValues.interpretation(genesis.get("interpretation"));
            var policy = Policy.parse(d.get("configuration"));
            var prior = Policy.parse(genesis.get("configuration"));
            Limits.parse(genesis.get("limits"));
            content(genesis.get("schema")); content(d.get("schema"));
            var operation = v.getAsJsonObject("initialization");
            number(operation.get("principal"), 0);
            wide(operation.get("operation"));
            var first = wide(v.get("first_partition"));
            positive(first.add(BigInteger.valueOf(policy.partitions()-1)));
            if (!initial.object().equals(basis.object()) || !initial.revision().equals(BigInteger.ONE) || bool(seed.get("retired")) ||
                !initial.digest().equals(content(seed.get("content")).sha256()) || !basis.digest().equals(content(stored.get("content")).sha256()) ||
                (basis.revision().equals(BigInteger.ONE) && !seed.equals(stored)) || prior.representation() != policy.representation() || prior.profile() != policy.profile() || prior.defaultCollation() != policy.defaultCollation() || !basis.object().scope().equals(scope(operation.get("scope"))) ||
                prior.partitions() != policy.partitions() || !prior.keyColumn().equals(policy.keyColumn())) throw incompatible("document-declaration-genesis");
            return new Declaration(number(v.get("namespace"), 1), Catalog.name(string(v.get("name"))), number(v.get("authorization"), 1),
                basis, policy, Limits.parse(d.get("limits")), bool(stored.get("retired")), first);
        }
    }
    public record Metadata(Declaration declaration, Schema schema) {
        static Metadata parse(JsonElement value, Connection c, long namespace, String name) {
            var v = object(value);
            var entry = Declaration.parse(v.get("declaration"));
            var schema = CatalogValues.schema(v.get("schema"));
            owns(c, entry.interpretation().object());
            if (entry.namespace() != namespace || !entry.name().equals(name) || !schema.object().equals(entry.interpretation().object().object()))
                throw incompatible("document-lookup-identity");
            return new Metadata(entry, schema);
        }
    }
    public record Preview(Position position, Optional<Declaration> current, Reason reason) {
        static Preview parse(JsonElement value, Original original) {
            var v = object(value);
            if (!v.get("binding").equals(original.wire().get("binding"))) throw incompatible("document-preview-identity");
            return new Preview(CatalogValues.position(v.get("position")), optional(v.get("current"), Declaration::parse), Logical.variant(Reason.class, v.get("reason")));
        }
    }
    public record Operation(Phase phase, Reason reason, Position position, long partitionCount, long initialized, Optional<Declaration> resulting) {
        static Operation parse(JsonElement value, Original original) {
            var v = object(value);
            var bind = v.getAsJsonObject("binding");
            if (!bind.equals(original.wire().get("binding"))) throw incompatible("document-operation-identity");
            String action = string(bind.get("action"));
            var phase = Logical.variant(Phase.class, v.get("phase"));
            var reason = Logical.variant(Reason.class, v.get("reason"));
            long count = number(v.get("partition_count"), 0), initialized = number(v.get("initialized"), 0);
            var first = zero(v.get("first_partition"));
            var entry = optional(v.get("resulting"), Declaration::parse);
            var owner = optional(v.get("owner"), x -> number(x, 0));
            long namespace = number(v.get("namespace"), 1);
            String name = Catalog.name(string(v.get("name")));
            content(v.get("intent"));
            if (owner.isPresent() != action.equals("create") || count > 0xffffffffL || initialized > count ||
                (phase == Phase.REJECTED) != (reason != Reason.NONE) || (count == 0) != (first.signum() == 0) ||
                (count == 0 && phase != Phase.REJECTED) || (!action.equals("create") && initialized != 0) ||
                (phase == Phase.ADMITTED && (entry.isPresent() || initialized != 0)) ||
                (phase == Phase.COMPLETE && (entry.isEmpty() || (action.equals("create") && count != initialized))) ||
                (phase == Phase.INITIALIZING && (entry.isEmpty() || !action.equals("create") || count == initialized)))
                throw incompatible("document-operation-progress");
            entry.ifPresent(result -> {
                if (!result.interpretation().object().wire().equals(bind.get("target")) || !result.name().equals(name) || result.namespace() != namespace ||
                    result.policy().partitions() != count || !result.firstPartition().equals(first) || (phase == Phase.COMPLETE && result.retired() != action.equals("drop")))
                    throw incompatible("document-result-identity");
            });
            return new Operation(phase, reason, CatalogValues.position(v.get("position")), count, initialized, entry);
        }
    }
}
