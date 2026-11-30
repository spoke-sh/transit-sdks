using System.Text.Json.Nodes;
using Transit.Client;
using Transit.Client.Internal;
using Transit.Station.Sdk.Internal;
using V = Transit.Client.Internal.Value;
using StationBridge = Transit.Station.Sdk.Internal.Bridge;
using StationApi = Transit.Station.Sdk.Internal.NativeApi;

namespace Transit.Station.Sdk;

public static partial class Catalog
{
    public enum RetainedKind { Table, Kv, Document }
    public sealed record RetainedReference
    {
        public string Slot { get; }
        public ulong Database { get; }
        public ulong Schema { get; }
        public ulong ObjectId { get; }
        public RetainedKind Kind { get; }
        public RetainedReference(string slot, ulong database, ulong schema, ulong objectId, RetainedKind kind) {
            var data=Fields(ParseSaved(slot),"definition","store","upload","job","source","request");
            Current(V.String(data["definition"]));
            var store=ParseInterpretation(data["store"]).Object;
            if (data["upload"] is {} u) {
                var upload=ParseInterpretation(u).Object;
                if (upload == store || upload.Scope != store.Scope || upload.Branch != store.Branch) throw new ArgumentException("Incompatible upload store");
            }
            var job=Fields(data["job"],"scope","principal","operation");
            if (ParseScope(job["scope"]) != store.Scope) throw new ArgumentException("Different job and result catalogs");
            V.Number(job["principal"],0); Wide(job["operation"]); Small(data["source"]); ParseContent(data["request"]);
            if (!Enum.IsDefined(kind) || database == schema || database == objectId || schema == objectId) throw new ArgumentException("Invalid source authority");
            Slot=slot; Database=Positive(database); Schema=Positive(schema); ObjectId=Positive(objectId); Kind=kind;
        }
    }
    public sealed record RetainedSource(Bytes Basis, Bytes Schema);
    public sealed record RetainedCursor(ulong Index, ulong Rows, Bytes Previous, bool Done, RetainedSource? Source)
    {
        public static RetainedCursor Start() => new(0,0,new Bytes(new byte[32]),false,null);
        internal JsonObject Wire() {
            if (Index == 0 && this != Start() || Index != 0 && Source is null) throw new ArgumentException("Invalid retained result cursor");
            return V.Obj(("index",Decimal(Index)),("rows",Decimal(Rows)),("previous",V.Hex(Digest(Previous).Copy())),("done",Done),
                ("source",Source is {} s ? V.Obj(("basis",V.Hex(Digest(s.Basis).Copy())),("schema",V.Hex(Digest(s.Schema).Copy()))) : null));
        }
    }
    public sealed class RetainedWork
    {
        public string Data { get; }
        internal bool Cancelling { get; }
        private RetainedWork(string saved,bool cancelling) { Data=saved; Cancelling=cancelling; }
        public static RetainedWork Restore(string saved) {
            var action=ParseSaved(V.Text(saved,16384))["action"];
            if (action is not JsonObject o || o.Count != 1 || !(o.ContainsKey("read") || o.ContainsKey("status") || o.ContainsKey("cancel"))) throw new ArgumentException("Invalid retained operation");
            return new(saved,o.ContainsKey("cancel"));
        }
    }
    public sealed record SelectOperations(ulong Job, ulong Pin, ulong? Release, ulong Append)
    {
        internal JsonObject Wire() {
            var ids = new HashSet<ulong> { Job, Pin, Append };
            if (ids.Count != 3 || (Release is ulong release && !ids.Add(release)))
                throw new ArgumentException("Expected distinct SELECT operations");
            return V.Obj(("job",Decimal(Positive(Job))),("pin",Decimal(Positive(Pin))),
                         ("release",Release is ulong id ? Decimal(Positive(id)) : null),("append",Decimal(Positive(Append))));
        }
    }
    public sealed class SelectPublication : IRecovery
    {
        private readonly string saved;
        public RetainedReference Reference { get; }
        public SelectPublication(string saved, RetainedReference reference) {
            this.saved = V.Text(saved,65536);
            ArgumentNullException.ThrowIfNull(reference);
            Reference = reference;
        }
        public string Save() => saved;
    }
    public sealed record EnqueuedRevision(ulong Operation, ulong First, ulong Next, Position Accepted);
    public abstract record RetainedReply;
    public sealed record RetainedPage(Bytes Arrow, byte Rows, ulong? Total, RetainedCursor Cursor, IReadOnlyList<Bytes> Commitments):RetainedReply;
    public enum RetainedPhase { Running, Complete, Cancelled, Rejected }
    public sealed record RetainedDecision(RetainedPhase Phase):RetainedReply;

    public sealed class RetainedClient : IAsyncDisposable
    {
        private readonly Worker<StationBridge,object?> worker;
        private RetainedClient(Worker<StationBridge,object?> worker) { this.worker=worker; }
        public static async Task<RetainedClient> OpenAsync(ClientConfig config,Credential identity,Connection connection,Uri resultUrl) =>
            new(await Worker<StationBridge,object?>.OpenAsync(() => StationBridge.OpenRetained(config,identity,connection,resultUrl),StationApi.MinimumStackBytes).ConfigureAwait(false));
        private Task<RetainedWork> Prepare(JsonObject action,CancellationToken cancellation) => worker.Invoke(b => {
            var reply=Result(b.UnifiedQuery(V.Obj(("retained",action))),"retained");
            return RetainedWork.Restore(V.String(Result(reply,"prepared")));
        },cancellation);
        private static JsonObject Source(RetainedReference reference) =>
            V.Obj(("kind",reference.Kind.ToString().ToLowerInvariant()),
                  ("authority",V.Obj(("database",Decimal(reference.Database)),("schema",Decimal(reference.Schema)),("table",Decimal(reference.ObjectId)))));
        public Task<RetainedWork> PrepareReadAsync(RetainedReference reference,RetainedCursor cursor,CancellationToken cancellation=default) {
            var read = Source(reference);
            read["slot"] = ParseSaved(reference.Slot);
            read["cursor"] = cursor.Wire();
            return Prepare(V.Obj(("read",read)),cancellation);
        }
        public Task<RetainedWork> PrepareReadPairAsync(RetainedReference first, RetainedReference second, RetainedCursor cursor, CancellationToken cancellation=default) {
            var slot = ParseSaved(first.Slot);
            if (!JsonNode.DeepEquals(slot, ParseSaved(second.Slot))) throw new ArgumentException("Retained sources refer to different query jobs");
            return Prepare(V.Obj(("read_pair",V.Obj(("slot",slot),("cursor",cursor.Wire()),("sources",new JsonArray(Source(first),Source(second)))))),cancellation);
        }
        public Task<RetainedWork> PrepareStatusAsync(RetainedReference first, RetainedReference? second=null, CancellationToken cancellation=default) {
            var slot=ParseSaved(first.Slot);
            var sources=new JsonArray(Source(first));
            if (second is not null) {
                if (!JsonNode.DeepEquals(slot,ParseSaved(second.Slot))) throw new ArgumentException("Retained sources refer to different query jobs");
                sources.Add(Source(second));
            }
            return Prepare(V.Obj(("status",V.Obj(("slot",slot),("sources",sources)))),cancellation);
        }
        public Task<SelectPublication> PrepareSelectAsync(string queue, string source, string sql,
            IReadOnlyList<Logical.Atom?> parameters, SelectOperations operations, CancellationToken cancellation=default) {
            var values = new JsonArray();
            foreach (var parameter in parameters) values.Add(parameter is null ? null : Logical.AtomWire(parameter));
            var input = V.Obj(("queue",ParseSaved(V.Text(queue,65536))),("source",ParseSaved(V.Text(source,65536))),
                              ("sql",V.Text(sql,65536)),("parameters",values),("operations",operations.Wire()));
            return worker.Invoke(b => {
                var reply = b.UnifiedQuery(V.Obj(("retained",V.Obj(("prepare_select",input)))),false);
                var value = Fields(Result(Result(reply,"retained"),"selection"),"saved","slot","authority","kind");
                var auth = Fields(value["authority"],"database","schema","table");
                var reference = new RetainedReference(value["slot"]!.ToJsonString(CatalogJson),Wide(auth["database"]),Wide(auth["schema"]),Wide(auth["table"]),value["kind"]?.GetValue<string>() switch { "document" => RetainedKind.Document, "kv" => RetainedKind.Kv, "table" => RetainedKind.Table, _ => throw new ArgumentException("Invalid retained source kind") });
                return new SelectPublication(V.String(value["saved"]), reference);
            },cancellation);
        }
        public Task<EnqueuedRevision> PublishSelectAsync(SelectPublication work, CancellationToken cancellation=default) {
            var action = V.Obj(("retained",V.Obj(("publish_select",work.Save()))));
            return worker.Invoke(b => {
                JsonNode? reply;
                try { reply = b.UnifiedQuery(action,true); }
                catch (TransitException e) when (e.Kind == ErrorKind.UnknownOutcome) { throw new Uncertain(work,e); }
                catch (OutOfMemoryException e) { throw new Uncertain(work,e); }
                try {
                    var receipt = Fields(Result(Result(reply,"retained"),"enqueued"),"append","first","next","accepted","observed_ms");
                    var append = Fields(receipt["append"],"target","operation","kind","producer","rows","payload","capture");
                    var first = Zero(receipt["first"]);
                    var next = Wide(receipt["next"]);
                    var at = ParsePosition(receipt["accepted"]);
                    if (V.String(append["kind"]) != "queue" || V.String(append["rows"]) != "1" ||
                        append["producer"] is not null || append["capture"] is not null || next - 1 != first || at.NextLsn == 0)
                        throw V.Incompatible("retained-publication");
                    return new EnqueuedRevision(Wide(append["operation"]!["operation"]),first,next,at);
                } catch (Exception e) { throw new Uncertain(work,e); }
            },cancellation);
        }
        public Task<RetainedWork> PrepareCancelAsync(RetainedReference reference,CancellationToken cancellation=default) =>
            Prepare(V.Obj(("cancel",V.Obj(("slot",ParseSaved(reference.Slot)),("database",Decimal(reference.Database))))),cancellation);
        public Task<RetainedReply> SendAsync(RetainedWork work,CancellationToken cancellation=default) => worker.Invoke<RetainedReply>(b => {
            var reply=Result(b.UnifiedQuery(V.Obj(("retained",V.Obj(("send",work.Data)))),work.Cancelling),"retained");
            if (reply is JsonObject phase && phase.ContainsKey("phase")) return new RetainedDecision(V.String(Result(reply,"phase")) switch {
                "running" when !work.Cancelling => RetainedPhase.Running, "rejected" => RetainedPhase.Rejected,
                "complete" => RetainedPhase.Complete, "cancelled" => RetainedPhase.Cancelled, _ => throw V.Incompatible("retained-cancel") });
            var page=Fields(Result(reply,"page"),"cursor","basis","schema","rows","total","arrow","commitments");
            var c=Fields(page["cursor"],"index","rows","previous","done","source");
            var s=Fields(c["source"],"basis","schema");
            var source=new RetainedSource(DigestHex(s["basis"]),DigestHex(s["schema"]));
            var cursor=new RetainedCursor(Wide(c["index"]),Zero(c["rows"]),DigestHex(c["previous"]),V.Boolean(c["done"]),source);
            ulong? total=page["total"] is {} t ? Zero(t) : null;
            if (source != new RetainedSource(DigestHex(page["basis"]),DigestHex(page["schema"])) || cursor.Done != total.HasValue || total.HasValue && total != cursor.Rows)
                throw V.Incompatible("retained-page");
            string encoded=V.Text(V.String(Result(page["arrow"],"base64")),87384);
            byte[] arrow=Convert.FromBase64String(encoded);
            if (arrow.Length > 65536 || Convert.ToBase64String(arrow) != encoded) throw V.Incompatible("retained-arrow");
            IReadOnlyList<Bytes> commitments = page["commitments"] switch {
                null => Array.Empty<Bytes>(),
                JsonArray { Count: 2 } pair => Array.AsReadOnly(new[] { DigestHex(pair[0]), DigestHex(pair[1]) }),
                _ => throw V.Incompatible("retained-commitments")
            };
            return new RetainedPage(new Bytes(arrow),checked((byte)V.Number(page["rows"],0)),total,cursor,commitments);
        },cancellation);
        public async ValueTask DisposeAsync() { try { await worker.CloseAsync().ConfigureAwait(false); } finally { worker.CloseSnapshot(); } }
    }
}
