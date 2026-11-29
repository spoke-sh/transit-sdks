using System.Text.Json.Nodes;
using V = Transit.Client.Internal.Value;

namespace Transit.Station.Sdk;

public static partial class Catalog
{
    public enum DocumentRepresentation { Tree, SqlRow }
    public enum DocumentProfile { Versioned, CausalCrdt }
    public enum DocumentCollation { Utf8Binary, AsciiCi, EbcdicCp037 }
    public enum DocumentPhase { Admitted, Initializing, Complete, Rejected, Cancelled }
    public enum DocumentReason { None, NameConflict, ObjectConflict, StaleDefinition, Dependency }
    public enum DocumentCommand { Admit, Inspect, Execute, Cancel }

    public sealed record DocumentPolicy(uint Partitions, ulong? KeyColumn, DocumentProfile Profile, uint FrequentPathThreshold,
        uint MaxShreddedColumns, DocumentCollation DefaultCollation, ulong? MaxAgeMs = null, ulong? MergeWindowRevisions = null, DocumentRepresentation Representation = DocumentRepresentation.Tree) {
        internal JsonObject Wire() {
            if (Partitions == 0 || FrequentPathThreshold is 0 or > 4096 || MaxShreddedColumns is 0 or > 256)
                throw new ArgumentException("Invalid Document partition or shredding budget");
            static string? Number(ulong? n) => n is {} value ? Catalog.Decimal(Positive(value)) : null;
            return V.Obj(("partitioning", V.Obj(("count", Partitions), ("key_column", Number(KeyColumn)), ("hash", "sha256_64"))),
                ("representation", Logical.EnumName(Representation)), ("profile", Logical.EnumName(Profile)), ("shredding", V.Obj(("frequent_path_threshold", FrequentPathThreshold),
                ("max_shredded_columns", MaxShreddedColumns), ("default_collation", Logical.EnumName(DefaultCollation)))),
                ("retention", V.Obj(("max_age_ms", Number(MaxAgeMs)), ("merge_window_revisions", Number(MergeWindowRevisions)))));
        }
        internal static DocumentPolicy Parse(JsonNode? raw) {
            var v = V.Object(raw);
            var p = V.Object(v["partitioning"]);
            var s = V.Object(v["shredding"]);
            var r = V.Object(v["retention"]);
            static ulong? Optional(JsonNode? n) => n is null ? null : Wide(n);
            var result = new DocumentPolicy(Small(p["count"], 1), Optional(p["key_column"]), Variant<DocumentProfile>(v["profile"]),
                Small(s["frequent_path_threshold"], 1), Small(s["max_shredded_columns"], 1), Variant<DocumentCollation>(s["default_collation"]),
                Optional(r["max_age_ms"]), Optional(r["merge_window_revisions"]), Variant<DocumentRepresentation>(v["representation"]));
            if (!JsonNode.DeepEquals(result.Wire(), v)) throw V.Incompatible("document-policy");
            return result;
        }
    }
    public sealed record DocumentLimits(uint ChangeBytes, ushort OperationsPerChange, ushort PathDepth, uint ReadSteps, uint ReadBytes, ushort UnresolvedConflicts) {
        internal JsonObject Wire() {
            if (ChangeBytes == 0 || OperationsPerChange == 0 || PathDepth == 0 || ReadSteps == 0 || ReadBytes == 0 || UnresolvedConflicts == 0)
                throw new ArgumentException("Expected positive Document limits");
            return V.Obj(("change_bytes", ChangeBytes), ("operations_per_change", (uint)OperationsPerChange), ("path_depth", (uint)PathDepth),
                ("read_steps", ReadSteps), ("read_bytes", ReadBytes), ("unresolved_conflicts", (uint)UnresolvedConflicts));
        }
        internal static DocumentLimits Parse(JsonNode? value) {
            var v = V.Object(value);
            return new(Small(v["change_bytes"], 1), checked((ushort)Small(v["operations_per_change"], 1)), checked((ushort)Small(v["path_depth"], 1)),
                Small(v["read_steps"], 1), Small(v["read_bytes"], 1), checked((ushort)Small(v["unresolved_conflicts"], 1)));
        }
    }
    private static JsonObject DocumentBasis(Interpretation value) => V.Obj(("object", value.Object.Wire()), ("revision", Catalog.Decimal(Positive(value.Revision))),
        ("digest", Convert.ToHexString(Digest(value.Digest).Copy()).ToLowerInvariant()));

    public abstract record DocumentChange {
        private protected DocumentChange() { }
        internal abstract JsonObject Wire();
    }
    public sealed record CreateDocument(ulong Owner, Schema Schema, DocumentPolicy Policy, DocumentLimits Limits) : DocumentChange {
        internal override JsonObject Wire() => V.Obj(("create", V.Obj(("owner", V.Counter(Owner, 0)), ("schema", Schema.Wire()), ("configuration", Policy.Wire()), ("limits", Limits.Wire()))));
    }
    public sealed record AlterDocument(Interpretation Expected, DocumentPolicy Policy, DocumentLimits Limits) : DocumentChange {
        internal override JsonObject Wire() => V.Obj(("alter", V.Obj(("expected", DocumentBasis(Expected)), ("configuration", Policy.Wire()), ("limits", Limits.Wire()))));
    }
    public sealed record RenameDocument(Interpretation Expected, string Name) : DocumentChange {
        internal override JsonObject Wire() => V.Obj(("rename", V.Obj(("expected", DocumentBasis(Expected)), ("name", Identifier(Name)))));
    }
    public sealed record DropDocument(Interpretation Expected) : DocumentChange {
        internal override JsonObject Wire() => V.Obj(("drop", DocumentBasis(Expected)));
    }

    public sealed class DocumentOriginal : SavedValue, IRecovery {
        private DocumentOriginal(JsonObject value) : base(value) { }
        public static DocumentOriginal Restore(string text) {
            var v = ParseSaved(text);
            ValidateAction(V.Obj(("documents", V.Obj(("preview", v)))));
            Current(V.String(v["definition"]));
            var caller = V.Object(v["connection"]);
            var binding = V.Object(v["binding"]);
            CheckBinding(binding, ParseConnection(caller), V.Number(caller["principal"]));
            string body = V.String(V.Object(v["original"])["base64"]);
            if (V.String(binding["action"]) is not ("create" or "alter" or "rename" or "drop") || binding["expected_data"] is not null ||
                body.Length == 0 || Convert.ToBase64String(Convert.FromBase64String(body)) != body) throw new ArgumentException("Invalid saved Document declaration");
            return new(v);
        }
        internal void Check(Connection connection, ulong principal) {
            if (!JsonNode.DeepEquals(Wire()["connection"], connection.Wire(principal))) throw new ArgumentException("Foreign Document original");
        }
    }
    public sealed record DocumentDeclaration(ulong Namespace, string Name, ulong Authorization, Interpretation Interpretation, DocumentPolicy Policy,
        DocumentLimits Limits, bool Retired, ulong FirstPartition) {
        internal static DocumentDeclaration Parse(JsonNode? value) {
            var v = V.Object(value);
            var stored = V.Object(v["stored"]);
            var seed = V.Object(v["seed"]);
            var d = V.Object(stored["declaration"]);
            var genesis = V.Object(seed["declaration"]);
            Current(V.String(d["definition"])); Current(V.String(genesis["definition"]));
            var basis = ParseInterpretation(d["interpretation"]);
            var initial = ParseInterpretation(genesis["interpretation"]);
            var policy = DocumentPolicy.Parse(d["configuration"]);
            var prior = DocumentPolicy.Parse(genesis["configuration"]);
            _ = DocumentLimits.Parse(genesis["limits"]);
            _ = ParseContent(genesis["schema"]); _ = ParseContent(d["schema"]);
            var initialization = V.Object(v["initialization"]);
            _ = V.Number(initialization["principal"]); _ = Wide(initialization["operation"]);
            ulong first = Wide(v["first_partition"]);
            _ = checked(first + ((ulong)policy.Partitions - 1));
            if (basis.Object != initial.Object || initial.Revision != 1 || V.Boolean(seed["retired"]) ||
                !initial.Digest.Equals(ParseContent(seed["content"]).Sha256) || !basis.Digest.Equals(ParseContent(stored["content"]).Sha256) ||
                (basis.Revision == 1 && !JsonNode.DeepEquals(seed, stored)) || prior.Representation != policy.Representation || prior.Profile != policy.Profile || prior.DefaultCollation != policy.DefaultCollation || basis.Object.Scope != ParseScope(initialization["scope"]) ||
                policy.Partitions != prior.Partitions || policy.KeyColumn != prior.KeyColumn) throw V.Incompatible("document-genesis");
            return new(V.Number(v["namespace"], 1), Identifier(V.String(v["name"])), V.Number(v["authorization"], 1),
                basis, policy, DocumentLimits.Parse(d["limits"]), V.Boolean(stored["retired"]), first);
        }
    }
    public sealed record DocumentMetadata(DocumentDeclaration Declaration, Schema Schema);
    public sealed record DocumentPreview(Position Position, DocumentDeclaration? Current, DocumentReason Reason);
    public sealed record DocumentOperation(DocumentPhase Phase, DocumentReason Reason, Position Position, uint PartitionCount, uint Initialized, DocumentDeclaration? Resulting) {
        internal static DocumentOperation Parse(JsonNode? raw, DocumentOriginal original) {
            var v = V.Object(raw);
            var binding = V.Object(v["binding"]);
            if (!JsonNode.DeepEquals(binding, original.Wire()["binding"])) throw V.Incompatible("document-operation-identity");
            string action = V.String(binding["action"]);
            var phase = Variant<DocumentPhase>(v["phase"]);
            var reason = Variant<DocumentReason>(v["reason"]);
            uint count = Small(v["partition_count"]), initialized = Small(v["initialized"]);
            ulong first = Zero(v["first_partition"]);
            ulong ns = V.Number(v["namespace"], 1);
            string name = Identifier(V.String(v["name"]));
            _ = ParseContent(v["intent"]);
            ulong? owner = v["owner"] is {} id ? V.Number(id) : null;
            var entry = v["resulting"] is {} result ? DocumentDeclaration.Parse(result) : null;
            if (owner.HasValue != (action == "create") || initialized > count || (phase == DocumentPhase.Rejected) != (reason != DocumentReason.None) ||
                (count == 0) != (first == 0) || (count == 0 && phase != DocumentPhase.Rejected) || (action != "create" && initialized != 0) ||
                (phase == DocumentPhase.Admitted && (entry is not null || initialized != 0)) ||
                (phase == DocumentPhase.Complete && (entry is null || (action == "create" && initialized != count))) ||
                (phase == DocumentPhase.Initializing && (entry is null || action != "create" || initialized == count))) throw V.Incompatible("document-operation-progress");
            if (entry is not null && (!JsonNode.DeepEquals(entry.Interpretation.Object.Wire(), binding["target"]) || entry.Name != name ||
                entry.Namespace != ns || entry.FirstPartition != first || entry.Policy.Partitions != count ||
                (phase == DocumentPhase.Complete && entry.Retired != (action == "drop")))) throw V.Incompatible("document-result-identity");
            return new(phase, reason, ParsePosition(v["position"]), count, initialized, entry);
        }
    }

    public sealed partial class Client {
        public Task<DocumentOriginal> PrepareDocumentAsync(string name, Identity identity, DocumentChange change, CancellationToken cancellation = default) {
            var action = change.Wire();
            string tag = Tag(action);
            var body = V.Object(action[tag]);
            var selected = V.Obj(("definition", ContractDefinition), ("namespace", identity.Namespace), ("operation", Catalog.Decimal(identity.Operation)),
                ("name", Identifier(name)), ("action", action));
            return Read(V.Obj(("documents", V.Obj(("prepare", selected)))), null, v => {
                var original = DocumentOriginal.Restore(V.Object(v).ToJsonString(CatalogJson));
                original.Check(Connection, principal);
                var binding = V.Object(original.Wire()["binding"]);
                var expected = tag switch { "create" => null, "drop" => body, _ => body["expected"] };
                var target = tag == "create" ? body["schema"]?["object"] : expected?["object"]?["object"];
                if (V.String(binding["action"]) != tag || Wide(binding["identity"]?["operation"]) != identity.Operation ||
                    !JsonNode.DeepEquals(target, binding["target"]?["object"]) || !JsonNode.DeepEquals(expected, binding["expected_definition"]))
                    throw V.Incompatible("document-prepared-identity");
                return original;
            }, cancellation, "documents", "prepared");
        }
        public Task<DocumentMetadata?> LookupDocumentAsync(string name, ulong ns = 1, CancellationToken cancellation = default) {
            var lookup = V.Obj(("name", Identifier(name)), ("namespace", V.Counter(ns)));
            return Read<DocumentMetadata?>(V.Obj(("documents", V.Obj(("lookup", lookup)))), null, v => {
                if (v is null) return null;
                var entry = DocumentDeclaration.Parse(v["declaration"]);
                var schema = ParseSchema(v["schema"]);
                Owns(Connection, entry.Interpretation.Object);
                if (entry.Name != name || entry.Namespace != ns || schema.ObjectId != entry.Interpretation.Object.ObjectId) throw V.Incompatible("document-lookup-identity");
                return new(entry, schema);
            }, cancellation, "documents", "lookup");
        }
        public Task<DocumentPreview> PreviewDocumentAsync(DocumentOriginal original, CancellationToken cancellation = default) {
            original.Check(Connection, principal);
            return Read<DocumentPreview>(V.Obj(("documents", V.Obj(("preview", original.Wire())))), null, v => {
                var raw = V.Object(v);
                if (!JsonNode.DeepEquals(raw["binding"], original.Wire()["binding"])) throw V.Incompatible("document-preview-identity");
                return new(ParsePosition(raw["position"]), raw["current"] is {} current ? DocumentDeclaration.Parse(current) : null, Variant<DocumentReason>(raw["reason"]));
            }, cancellation, "documents", "preview");
        }
        public Task<DocumentOperation?> DocumentOperationAsync(DocumentOriginal original, DocumentCommand command, int steps = 32, CancellationToken cancellation = default) {
            original.Check(Connection, principal);
            if (command != DocumentCommand.Admit && steps is < 1 or > 256) throw new ArgumentOutOfRangeException(nameof(steps));
            var action = command == DocumentCommand.Admit ? V.Obj(("admit", original.Wire())) :
                V.Obj(("operation", V.Obj(("original", original.Wire()), ("command", Logical.EnumName(command)), ("steps", steps))));
            bool inspect = command == DocumentCommand.Inspect;
            return Read<DocumentOperation?>(V.Obj(("documents", action)), inspect ? null : original,
                v => inspect && v is null ? null : DocumentOperation.Parse(v, original), cancellation, "documents", "operation");
        }
    }
}
