using System.Text.Json.Nodes;
using Transit.Client;
using V = Transit.Client.Internal.Value;
using B = Transit.Station.Sdk.Internal.Bridge;

namespace Transit.Station.Sdk;

public static partial class Catalog
{
    public sealed class CaptureDeclaration : SavedValue
    {
        public ExchangeProtocol Protocol { get; }
        public uint MaxMembers { get; }
        private CaptureDeclaration(JsonObject saved) : base(saved)
        {
            B.Validate("CaptureAction", V.Obj(("create", saved.DeepClone())));
            Current(V.String(saved["definition"]));
            foreach (string key in new[] { "namespace", "id", "pid", "deadline_ms" }) Wide(saved[key]);
            Zero(saved["writer"]);
            DigestHex(saved["endpoint"]);
            DigestHex(saved["policy"]);
            Protocol = Small(saved["protocol"]) switch {
                1 => ExchangeProtocol.Http, 2 => ExchangeProtocol.Grpc, _ => throw new ArgumentException("Unknown capture protocol")
            };
            var limits = V.Object(saved["limits"]);
            MaxMembers = Small(limits["segments"], 1);
            Small(limits["segment_bytes"], 1);
            Wide(limits["capture_bytes"]);
        }
        public static CaptureDeclaration Restore(string saved) => new(ParseSaved(V.Text(saved, 16384)));
        public ReplayReference Replay(Bytes chain) => ReplayReference.Restore(V.Obj(("capture", Wire()),
            ("chain", V.Hex(Digest(chain).Copy()))).ToJsonString(CatalogJson));
    }
    public sealed class CaptureRequest
    {
        private readonly CaptureDeclaration declaration;
        internal CaptureDeclaration Declaration => declaration;
        private readonly string request;
        private readonly string? trust;
        public CaptureRequest(CaptureDeclaration declaration, string savedRoute, Bytes? trustDigest, Bytes metadata, Bytes data)
        {
            this.declaration = declaration;
            var route = ParseSaved(V.Text(savedRoute, 65536));
            if (V.Object(route["endpoint"])["ca_file"] != null) throw new ArgumentException("Use the installed trust digest");
            bool grpc = declaration.Protocol == ExchangeProtocol.Grpc;
            if (metadata.Length is < 1 or > 8192 || data.Length > (grpc ? 65544 : 65536))
                throw new ArgumentException("Invalid capture request length");
            trust = trustDigest == null ? null : V.Hex(Digest(trustDigest).Copy());
            var payload = V.Obj(("route", route), ("metadata", Blob(metadata.Copy())),
                (grpc ? "batch" : "body", V.Obj(("base64", Convert.ToBase64String(data.Copy())))));
            request = V.Obj((grpc ? "grpc" : "http", payload)).ToJsonString(CatalogJson);
        }
        internal JsonObject Action(uint ordinal)
        {
            if (ordinal >= declaration.MaxMembers) throw new ArgumentOutOfRangeException(nameof(ordinal));
            return V.Obj(("prepare", V.Obj(("capture", declaration.Wire()), ("ordinal", ordinal),
                ("trust_digest", trust), ("request", ParseSaved(request)))));
        }
    }
    public enum CaptureReason { Retry, Redirect, Reconcile, Cancel }
    public sealed record CaptureLineage(ulong Root, ulong Parent, ulong Child, uint Ordinal, CaptureReason Reason,
        ulong Policy, ulong PolicyRevision, Bytes RootDigest, Bytes ParentDigest, Bytes ChildDigest, Bytes RequestDigest, string RootInput);
    public sealed record PreparationFailure(Bytes Declaration, Bytes Proposal, string Input, string DiagnosticJson)
    {
        public JsonObject Diagnostic => JsonNode.Parse(DiagnosticJson)!.AsObject();
        internal static PreparationFailure Parse(JsonNode? raw, CaptureDeclaration original)
        {
            var row = V.Object(raw);
            var diagnostic = V.Object(row["diagnostic"]);
            var id = V.Object(diagnostic["identity"]);
            var saved = original.Wire();
            if (V.String(diagnostic["code"]) != "exchange.preparation_failed" || V.String(diagnostic["stage"]) != "prepare" ||
                V.String(diagnostic["outcome"]) != "not_applicable" || V.String(diagnostic["evidence"]) != "domain_status" ||
                V.String(id["domain"]) != "exchange" || !JsonNode.DeepEquals(id["id"], saved["id"]) ||
                !JsonNode.DeepEquals(row["input"], saved["input"])) throw V.Incompatible("capture-preparation");
            return new(DigestHex(row["declaration"]), DigestHex(row["proposal"]), V.Object(row["input"]).ToJsonString(CatalogJson), diagnostic.ToJsonString(CatalogJson));
        }
    }
    public sealed class PreparationRefused(PreparationFailure failure) : Exception("Exchange preparation was refused")
    {
        public PreparationFailure Failure { get; } = failure;
    }
    public sealed record CaptureReceipt(Bytes Declaration, uint Ordinal, bool Last);
    public sealed record CaptureTerminal(uint Ordinal, uint Kind, uint Code);
    public sealed record CaptureFailure(string Reason, Coverage Prefix);
    public enum CaptureDisposition { Observed, ClosedUnknown, NotDispatched, Cancelled, Abandoned }
    public sealed record CaptureOutcome(Bytes Declaration, ulong? Effect, ulong? Attempt, CaptureDisposition Disposition,
                                        Coverage Coverage, CaptureTerminal? Terminal, CaptureFailure? Failure)
    {
        internal static CaptureOutcome Parse(JsonNode? value)
        {
            var row = V.Object(value);
            var coverage = Catalog.Coverage.Parse(row["coverage"]);
            CaptureTerminal? terminal = null;
            if (row["terminal"] is JsonObject t) {
                terminal = new(Small(t["ordinal"]), Small(t["kind"]), Small(t["code"]));
                if ((ulong)terminal.Ordinal + 1 != coverage.Members) throw V.Incompatible("capture-terminal-ordinal");
            }
            ulong? effect = row["effect"] == null ? null : Wide(row["effect"]);
            ulong? attempt = row["attempt"] == null ? null : Wide(row["attempt"]);
            var disposition = Variant<CaptureDisposition>(row["disposition"]);
            if (disposition == CaptureDisposition.Observed && (terminal == null || effect == null || attempt == null))
                throw V.Incompatible("capture-observation");
            CaptureFailure? failure = row["failure"] is JsonObject f
                ? new(V.String(f["cause"]!["reason"]), Catalog.Coverage.Parse(f["prefix"])) : null;
            return new(DigestHex(row["capture"]), effect, attempt, disposition, coverage, terminal, failure);
        }
    }
    public sealed class SavedCaptureAction : SavedValue, IRecovery
    {
        internal SavedCaptureAction(JsonObject value) : base(value) { B.Validate("CaptureAction", value); }
    }
    public sealed partial class Client
    {
        private Task<T> CaptureWork<T>(JsonObject action, Func<JsonObject,T> decode, CancellationToken cancellation)
        {
            cancellation.ThrowIfCancellationRequested();
            var original = new SavedCaptureAction(action);
            return worker.Invoke(b => {
                JsonObject reply;
                try { reply = b.StationCall(action, B.StationFamily.Capture, true); }
                catch (TransitException error) when (error.Kind == ErrorKind.UnknownOutcome) { throw new Uncertain(original, error); }
                catch (OutOfMemoryException error) { throw new Uncertain(original, error); }
                try { return decode(reply); } catch (PreparationRefused) { throw; } catch (Exception error) { throw new Uncertain(original, error); }
            });
        }
        private Task CaptureControl(string operation, CaptureDeclaration declaration, CancellationToken cancellation) =>
            CaptureWork(V.Obj((operation, declaration.Wire())), reply => {
                if (V.Object(Result(reply, "done")).Count != 0) throw V.Incompatible("capture-receipt");
                return true;
            }, cancellation);
        public Task CreateCaptureAsync(CaptureDeclaration declaration, CancellationToken cancellation = default) =>
            CaptureControl("create", declaration, cancellation);
        public Task AbandonCaptureAsync(CaptureDeclaration declaration, CancellationToken cancellation = default) =>
            CaptureControl("abandon", declaration, cancellation);
        public Task RetireCaptureAsync(CaptureDeclaration declaration, CancellationToken cancellation = default) =>
            CaptureControl("retire", declaration, cancellation);
        public Task ConfigureCaptureAttemptsAsync(CaptureDeclaration original, uint limit, CancellationToken cancellation = default)
        {
            if (limit == 0) throw new ArgumentOutOfRangeException(nameof(limit));
            return CaptureWork(V.Obj(("attempts", V.Obj(("capture", original.Wire()), ("limit", limit)))), reply => {
                if (V.Object(Result(reply, "done")).Count != 0) throw V.Incompatible("capture-attempts");
                return true;
            }, cancellation);
        }
        public Task<CaptureLineage> FollowupCaptureAsync(CaptureRequest parent, CaptureReason reason, CaptureRequest child,
                                                          CancellationToken cancellation = default)
        {
            var previous = V.Object(parent.Action(0)["prepare"]);
            var first = V.Object(child.Action(0)["prepare"]).DeepClone();
            var routes = V.Object(previous["request"]);
            if (!Enum.IsDefined(reason) || !V.Object(first["request"]).ContainsKey(Tag(routes)) ||
                (routes.ContainsKey("grpc") && reason != CaptureReason.Retry)) throw new ArgumentException("Invalid Exchange followup");
            var label = reason.ToString().ToLowerInvariant();
            var action = V.Obj(("followup", V.Obj(("parent", previous["capture"]!.DeepClone()), ("reason", label),
                ("parent_http_route", routes["http"]?["route"]?.DeepClone()), ("first", first))));
            return CaptureWork(action, reply => {
                var link = V.Object(Result(reply, "lineage"));
                var decision = V.Object(link["decision"]);
                if (!JsonNode.DeepEquals(link["parent"], previous["capture"]!["id"]) ||
                    !JsonNode.DeepEquals(link["child"], first["capture"]!["id"]) || V.String(decision["reason"]) != label)
                    throw V.Incompatible("capture-lineage");
                return new CaptureLineage(Wide(link["root"]), Wide(link["parent"]), Wide(link["child"]), Small(link["ordinal"], 2), reason,
                    Wide(decision["policy"]), Wide(decision["revision"]), DigestHex(link["root_digest"]), DigestHex(link["parent_digest"]),
                    DigestHex(link["child_digest"]), DigestHex(decision["context"]), V.Object(link["root_input"]).ToJsonString(CatalogJson));
            }, cancellation);
        }
        public Task<PreparationFailure?> PreparationFailureAsync(CaptureDeclaration original, CancellationToken cancellation = default)
        {
            cancellation.ThrowIfCancellationRequested();
            return worker.Invoke(b => {
                var reply = b.StationCall(V.Obj(("preparation_failure", original.Wire())), B.StationFamily.Capture, false);
                var value = Result(reply, "preparation_failure");
                return value == null ? null : PreparationFailure.Parse(value, original);
            });
        }
        public Task<CaptureReceipt> PrepareCaptureMemberAsync(CaptureRequest request, uint ordinal, CancellationToken cancellation = default) =>
            CaptureWork(request.Action(ordinal), reply => {
                if (reply.ContainsKey("preparation_failure")) throw new PreparationRefused(PreparationFailure.Parse(reply["preparation_failure"], request.Declaration));
                var receipt = V.Object(Result(reply, "prepared"));
                if (Small(receipt["ordinal"]) != ordinal) throw V.Incompatible("capture-member-ordinal");
                return new CaptureReceipt(DigestHex(receipt["declaration"]), ordinal, V.Boolean(receipt["last"]));
            }, cancellation);
    }
    public sealed partial class BehaviorTurn
    {
        public void FreezeRequest(CaptureDeclaration declaration) => Work("freeze_request", declaration.Wire(), "done");
        public PreparationFailure CompletePreparation(CaptureDeclaration declaration) =>
            PreparationFailure.Parse(Work("complete_preparation", declaration.Wire(), "not_dispatched"), declaration);
        public CaptureOutcome CompleteCaller(CaptureDeclaration declaration) =>
            CaptureOutcome.Parse(Work("complete_caller", declaration.Wire(), "outcome"));
    }
}
