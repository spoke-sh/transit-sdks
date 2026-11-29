using System.Text.Json.Nodes;
using Transit.Client;
using Transit.Client.Internal;
using V = Transit.Client.Internal.Value;
using B = Transit.Station.Sdk.Internal.Bridge;

namespace Transit.Station.Sdk;

public static partial class Catalog
{
    private static string DocumentId(byte[] id)
    {
        ArgumentNullException.ThrowIfNull(id);
        if (id.Length != 16 || id.All(b => b == 0)) throw new ArgumentException("Expected a nonzero 16-byte Document identity");
        return V.Hex(id);
    }
    public sealed class DocumentProposal : SavedValue
    {
        private DocumentProposal(JsonObject wire) : base(wire) { }
        public static DocumentProposal Restore(string saved)
        {
            var proposal = ParseSaved(V.Text(saved, Limit("handler_action_bytes")));
            Current(V.String(proposal["definition"]));
            B.Validate("DocumentCodecAction", V.Obj(("prepare", proposal)));
            return new(proposal);
        }
        public static DocumentProposal Create(byte[] document, ulong mergeEpoch, ulong baseRevision, JsonObject change, uint byteLimit = 65536)
        {
            if (byteLimit is 0 or > 65536) throw new ArgumentOutOfRangeException(nameof(byteLimit));
            var input = V.Obj(("definition", ContractDefinition), ("document", DocumentId(document)), ("merge_epoch", Decimal(Positive(mergeEpoch))),
                ("base_revision", Decimal(baseRevision)), ("change", change.DeepClone()), ("byte_limit", byteLimit));
            return Restore(input.ToJsonString(CatalogJson));
        }
        public async Task<PreparedDocumentChange> PrepareAsync(string? nativeDirectory = null)
        {
            var worker = await Worker<B,object?>.OpenAsync(() => new B(nativeDirectory), Internal.NativeApi.MinimumStackBytes).ConfigureAwait(false);
            try {
                return await worker.Invoke(bridge => {
                    var input = Wire();
                    var result = V.Object(Result(bridge.DocumentCodec(V.Obj(("prepare", input))), "prepared"));
                    return new PreparedDocumentChange(result, input);
                }).ConfigureAwait(false);
            } finally { await worker.CloseAsync().ConfigureAwait(false); }
        }
    }
    public sealed class PreparedDocumentChange : SavedValue
    {
        public Bytes Payload { get; }
        internal PreparedDocumentChange(JsonObject result, JsonObject input) : base(result)
        {
            var request = V.Object(input["change"]);
            string kind = Tag(request);
            var change = V.Object(request[kind]);
            JsonObject? replica = null;
            int operations = 1;
            if (kind == "causal") {
                ulong sequence = Wide(change["sequence"]);
                replica = V.Obj(("id", change["replica"]!.DeepClone()), ("epoch", input["merge_epoch"]!.DeepClone()),
                    ("sequence", Decimal(sequence)), ("preceding_sequence", Decimal(sequence - 1)));
                operations = change["edits"]!.AsArray().Count;
            }
            string? parent = kind == "merge" ? Decimal(Math.Min(Wide(change["left"]!["through_revision"]),Wide(change["right"]!["through_revision"]))) : null;
            var lineage = V.Obj(("profile", kind == "causal" ? "causal_crdt" : "versioned"), ("merge_epoch", input["merge_epoch"]!.DeepClone()),
                ("base_revision", input["base_revision"]!.DeepClone()), ("parent_revision",parent), ("replica",replica), ("raw_span",null));
            Payload = ReadBlob(result["payload"], checked((int)Small(input["byte_limit"],1)));
            if (V.String(result["definition"]) != ContractDefinition || !JsonNode.DeepEquals(result["document"], input["document"]) ||
                !JsonNode.DeepEquals(result["lineage"], lineage) || Small(result["operations"],1) != operations || Payload.Length == 0)
                throw V.Incompatible("prepared-document-binding");
        }
    }
    public sealed class DocumentHead
    {
        public Bytes Id { get; }
        public ulong Revision { get; }
        public ulong MergeEpoch { get; }
        public Position Accepted { get; }
        public ulong? DeletedRevision { get; }
        public uint? UnresolvedConflicts { get; }
        internal JsonObject Cut { get; }
        internal JsonNode Partition { get; }
        internal DocumentHead(JsonObject value, byte[] id, JsonNode partition)
        {
            string tag = Tag(value);
            var observed = V.Object(value[tag]);
            Cut = V.Object(observed[tag == "live" ? "cut" : "previous"]);
            var target = V.Object(Cut["target"]);
            var selected = V.Object(target["partition"]);
            Current(V.String(selected["definition"]));
            Partition = partition;
            var current = ParseInterpretation(partition["interpretation"]);
            var basis = ParseInterpretation(selected["interpretation"]);
            Id = new Bytes(id);
            Revision = Wide(Cut["accepted_revision"]);
            MergeEpoch = Wide(Cut["merge_epoch"]);
            Accepted = ParsePosition(Cut["accepted"]);
            _ = ParseContent(Cut["state"]);
            if (V.String(target["document"]) != DocumentId(id) || !JsonNode.DeepEquals(selected["partition"], partition["partition"]) ||
                basis.Object != current.Object || basis.Revision > current.Revision || (basis.Revision == current.Revision && basis != current) ||
                Accepted.NextLsn == 0 || Wide(Cut["retained_from"]) > Revision)
                throw V.Incompatible("document-head-basis");
            if (tag == "live") UnresolvedConflicts = Small(observed["unresolved_conflicts"]);
            else if (tag == "deleted") {
                DeletedRevision = Wide(observed["deleted_revision"]);
                var at = ParsePosition(observed["accepted"]);
                if (Revision == ulong.MaxValue || DeletedRevision != Revision + 1 || at.Partition != Accepted.Partition || at.NextLsn <= Accepted.NextLsn)
                    throw V.Incompatible("document-tombstone");
            } else throw V.Incompatible("document-head");
        }
    }
    public sealed partial class BehaviorTurn
    {
        public DocumentHead? ReadDocument(byte[] id)
        {
            var partition = binding.Partition ?? throw new ArgumentException("No actor Document partition");
            var head = Work("document_head", JsonValue.Create(DocumentId(id)), "document_head");
            return head == null ? null : new DocumentHead(V.Object(head), id, partition);
        }
        public void ChangeDocument(DocumentProposal proposal) => Work("document_change", proposal.Wire(), "done");
        public void WriteDocument(PreparedDocumentChange prepared) => Work("document_mutation", prepared.Wire(), "done");
        public void DeleteDocument(DocumentHead head)
        {
            if (head.DeletedRevision != null || !JsonNode.DeepEquals(head.Partition, binding.Partition))
                throw new ArgumentException("Expected a live head from the actor's Document partition");
            Work("document_delete", head.Cut.DeepClone(), "done");
        }
    }
}
