package io.transit.sdk.station;

import com.google.gson.*;
import io.transit.client.*;
import io.transit.client.internal.Worker;
import java.math.BigInteger;
import java.net.URI;
import java.util.*;
import java.util.concurrent.CompletableFuture;
import static io.transit.client.internal.Values.*;
import static io.transit.sdk.station.CatalogValues.*;
import static io.transit.sdk.station.Logical.fields;

/** Signed requester for a finite service-managed query. */
public final class Retained {
    private Retained() {}
    public enum Kind { TABLE, KV, DOCUMENT }
    public record Reference(String slot, BigInteger database, BigInteger schema, BigInteger objectId, Kind kind) {
        public Reference {
            var data = fields(parseSaved(slot), "definition", "store", "upload", "job", "source", "request");
            Catalog.definition(string(data.get("definition")));
            var store = interpretation(data.get("store")).object();
            if (!data.get("upload").isJsonNull()) {
                var upload = interpretation(data.get("upload")).object();
                if (store.equals(upload) || !store.scope().equals(upload.scope()) || !store.branch().equals(upload.branch()))
                    throw new IllegalArgumentException("Expected distinct result and upload objects on one branch");
            }
            var job = fields(data.get("job"), "scope", "principal", "operation");
            if (!scope(job.get("scope")).equals(store.scope())) throw new IllegalArgumentException("Different job and store catalogs");
            number(job.get("principal"), 0); wide(job.get("operation")); content(data.get("request"));
            if (number(data.get("source"),0) > 0xffffffffL) throw new IllegalArgumentException("Invalid source ordinal");
            Catalog.positive(database); Catalog.positive(schema); Catalog.positive(objectId);
            Set.of(database, schema, objectId);
            Objects.requireNonNull(kind);
        }
    }
    public record Source(Bytes basis, Bytes schema) {
        public Source { Catalog.digest(basis); Catalog.digest(schema); }
    }
    public record Cursor(BigInteger index, BigInteger rows, Bytes previous, boolean done, Optional<Source> source) {
        public Cursor {
            u64(index); u64(rows); Catalog.digest(previous); Objects.requireNonNull(source);
            if (index.signum() == 0) {
                if (rows.signum() != 0 || done || source.isPresent() || !previous.equals(new Bytes(new byte[32])))
                    throw new IllegalArgumentException("Invalid initial cursor");
            } else if (source.isEmpty()) throw new IllegalArgumentException("Missing retained source evidence");
        }
        public static Cursor start() { return new Cursor(BigInteger.ZERO, BigInteger.ZERO, new Bytes(new byte[32]), false, Optional.empty()); }
        JsonObject wire() {
            return obj("index",index.toString(),"rows",rows.toString(),"previous",Catalog.hex(previous),"done",done,
                "source",source.map(s -> obj("basis",Catalog.hex(s.basis()),"schema",Catalog.hex(s.schema()))).orElse(null));
        }
    }
    public static final class Prepared {
        private final String data;
        private final boolean cancelling;
        private Prepared(String data, boolean cancelling) { this.data=data; this.cancelling=cancelling; }
        public String save() { return data; }
        public static Prepared restore(String saved) {
            var action = parseSaved(text(saved, 16384)).get("action");
            String key = tag(object(action));
            if (!Set.of("read","status","cancel").contains(key)) throw new IllegalArgumentException("Unknown retained operation");
            return new Prepared(saved, key.equals("cancel"));
        }
    }
    public record SelectOperations(BigInteger job, BigInteger pin, BigInteger release, BigInteger append) {
        public SelectOperations {
            for (var id : release == null ? Set.of(job, pin, append) : Set.of(job, pin, release, append)) Catalog.positive(id);
        }
        JsonObject wire() {
            var value = obj("job", job.toString(), "pin", pin.toString(), "append", append.toString());
            if (release != null) value.addProperty("release", release.toString());
            return value;
        }
    }
    public record SelectPublication(String save, Reference reference) implements Catalog.Recovery {
        public SelectPublication {
            text(save, 65536);
            Objects.requireNonNull(reference);
        }
        @Override public String toString() { return "SelectPublication[owned signed publication]"; }
    }
    public record Enqueued(BigInteger operation, BigInteger first, BigInteger next, Catalog.Position accepted) {}
    public sealed interface Reply permits Page, Phase {}
    public record Page(Bytes arrow, int rows, Optional<BigInteger> total, Cursor cursor, List<Bytes> commitments) implements Reply {
        public Page { commitments = List.copyOf(commitments); }
    }
    public enum Phase implements Reply { RUNNING, COMPLETE, CANCELLED, REJECTED }

    public static final class Client implements AutoCloseable {
        private final Worker<Bridge,Void> worker;
        public Client(ClientConfig config, Credential credential, Catalog.Connection connection, URI resultUrl) {
            worker = new Worker<>(() -> Bridge.retained(config,credential,connection,resultUrl));
        }
        private CompletableFuture<Prepared> prepare(JsonObject work) {
            return worker.submit(b -> {
                var reply = b.unifiedQuery(obj("retained",work),false);
                return Prepared.restore(string(result(result(reply,"retained"),"prepared")));
            });
        }
        private static JsonObject source(Reference ref) {
            return obj("kind", ref.kind().name().toLowerCase(Locale.ROOT),
                "authority", obj("database",ref.database().toString(),"schema",ref.schema().toString(),"table",ref.objectId().toString()));
        }
        public CompletableFuture<Prepared> prepareRead(Reference ref, Cursor cursor) {
            var read = source(ref);
            read.add("slot", parseSaved(ref.slot()));
            read.add("cursor", cursor.wire());
            return prepare(obj("read",read));
        }
        public CompletableFuture<Prepared> prepareReadPair(Reference first, Reference second, Cursor cursor) {
            var slot = parseSaved(first.slot());
            if (!slot.equals(parseSaved(second.slot()))) throw new IllegalArgumentException("Retained sources refer to different query jobs");
            var sources = new JsonArray();
            sources.add(source(first));
            sources.add(source(second));
            return prepare(obj("read_pair",obj("slot",slot,"cursor",cursor.wire(),"sources",sources)));
        }
        public CompletableFuture<Prepared> prepareStatus(Reference first, Optional<Reference> second) {
            var slot = parseSaved(first.slot());
            var sources = new JsonArray();
            sources.add(source(first));
            second.ifPresent(other -> {
                if (!slot.equals(parseSaved(other.slot()))) throw new IllegalArgumentException("Retained sources refer to different query jobs");
                sources.add(source(other));
            });
            return prepare(obj("status",obj("slot",slot,"sources",sources)));
        }
        public CompletableFuture<SelectPublication> prepareSelect(String queue, String source, String sql,
                List<Optional<Logical.Atom>> parameters, SelectOperations operations) {
            var values = new JsonArray();
            for (var parameter : parameters) values.add(parameter.map(Logical::atomWire).orElse(null));
            var input = obj("queue",parseSaved(text(queue,65536)), "source",parseSaved(text(source,65536)),
                "sql",text(sql,65536), "parameters",values, "operations",operations.wire());
            return worker.submit(b -> {
                var reply = b.unifiedQuery(obj("retained",obj("prepare_select",input)),false);
                var value = fields(result(result(reply,"retained"),"selection"),"saved","slot","authority","kind");
                var auth = fields(value.get("authority"),"database","schema","table");
                var ref = new Reference(value.get("slot").toString(),wide(auth.get("database")),wide(auth.get("schema")),wide(auth.get("table")),switch (string(value.get("kind"))) { case "document" -> Kind.DOCUMENT; case "kv" -> Kind.KV; case "table" -> Kind.TABLE; default -> throw new IllegalArgumentException("Invalid retained source kind"); });
                return new SelectPublication(string(value.get("saved")),ref);
            });
        }
        public CompletableFuture<Enqueued> publishSelect(SelectPublication work) {
            var action = obj("retained",obj("publish_select",work.save()));
            return worker.submit(b -> {
                JsonElement reply;
                try { reply = b.unifiedQuery(action,true); }
                catch (TransitException e) {
                    if (e.kind() == TransitException.Kind.UNKNOWN_OUTCOME) throw new Catalog.Uncertain(work,e);
                    throw e;
                } catch (OutOfMemoryError e) { throw new Catalog.Uncertain(work,e); }
                try {
                    var receipt = fields(result(result(reply,"retained"),"enqueued"),"append","first","next","accepted","observed_ms");
                    var append = fields(receipt.get("append"),"target","operation","kind","producer","rows","payload","capture");
                    var first = zero(receipt.get("first"));
                    var next = wide(receipt.get("next"));
                    var at = position(receipt.get("accepted"));
                    if (!string(append.get("kind")).equals("queue") || !string(append.get("rows")).equals("1") ||
                        !append.get("producer").isJsonNull() || !append.get("capture").isJsonNull() ||
                        !next.equals(first.add(BigInteger.ONE)) || at.nextLsn().signum() == 0) throw incompatible("retained-publication");
                    var operation = wide(object(append.get("operation")).get("operation"));
                    return new Enqueued(operation,first,next,at);
                } catch (RuntimeException | OutOfMemoryError e) { throw new Catalog.Uncertain(work,e); }
            });
        }
        public CompletableFuture<Prepared> prepareCancel(Reference ref) {
            return prepare(obj("cancel",obj("slot",parseSaved(ref.slot()),"database",ref.database().toString())));
        }
        public CompletableFuture<Reply> send(Prepared work) {
            return worker.submit(b -> {
                var reply = result(b.unifiedQuery(obj("retained",obj("send",work.save())),work.cancelling),"retained");
                if (object(reply).has("phase")) return switch (string(result(reply,"phase"))) {
                    case "complete" -> Phase.COMPLETE; case "cancelled" -> Phase.CANCELLED;
                    case "rejected" -> Phase.REJECTED;
                    case "running" -> {
                        if (work.cancelling) throw incompatible("retained-cancel");
                        yield Phase.RUNNING;
                    }
                    default -> throw incompatible("retained-phase");
                };
                var page = fields(result(reply,"page"),"cursor","basis","schema","rows","total","arrow","commitments");
                var c = fields(page.get("cursor"),"index","rows","previous","done","source");
                var s = fields(c.get("source"),"basis","schema");
                var source = new Source(digestHex(s.get("basis")),digestHex(s.get("schema")));
                var cursor = new Cursor(wide(c.get("index")),zero(c.get("rows")),digestHex(c.get("previous")),bool(c.get("done")),Optional.of(source));
                var total = optional(page.get("total"), CatalogValues::zero);
                if (!source.equals(new Source(digestHex(page.get("basis")),digestHex(page.get("schema")))) || cursor.done() != total.isPresent()
                    || total.isPresent() && !total.get().equals(cursor.rows())) throw incompatible("retained-page");
                String encoded = text(string(result(page.get("arrow"),"base64")),87384);
                byte[] arrow = Base64.getDecoder().decode(encoded);
                long rows = number(page.get("rows"),0);
                if (rows > 255 || arrow.length > 65536 || !Base64.getEncoder().encodeToString(arrow).equals(encoded))
                    throw incompatible("retained-arrow");
                var members = page.get("commitments");
                List<Bytes> commitments = List.of();
                if (!members.isJsonNull()) {
                    if (!members.isJsonArray() || members.getAsJsonArray().size() != 2) throw incompatible("retained-commitments");
                    var pair = members.getAsJsonArray();
                    commitments = List.of(digestHex(pair.get(0)), digestHex(pair.get(1)));
                }
                return new Page(new Bytes(arrow), (int)rows, total, cursor, commitments);
            });
        }
        @Override public void close() { worker.close(); }
    }
}
