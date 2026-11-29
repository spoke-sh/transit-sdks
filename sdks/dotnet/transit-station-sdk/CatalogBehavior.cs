using System.Reflection;
using System.Runtime.CompilerServices;
using System.Text.Json.Nodes;
using Transit.Client;
using Transit.Station.Sdk.Internal;
using V = Transit.Client.Internal.Value;
using B = Transit.Station.Sdk.Internal.Bridge;

namespace Transit.Station.Sdk;

public static partial class Catalog
{
    public sealed class ActorBinding : SavedValue, IRecovery
    {
        public Connection Connection { get; }
        public ulong Pid { get; }
        public ulong Principal { get; }
        public ulong Generation { get; }
        public string TableName { get; }
        internal JsonNode Inbox => Wire()["actor"]!["inbox"]!;
        internal JsonNode? Partition => Wire()["actor"]!["document"];
        private ActorBinding(JsonObject saved) : base(saved)
        {
            var actor = V.Object(saved["actor"]);
            var activation = V.Object(saved["activation"]);
            Current(V.String(actor["definition"]));
            Connection = ParseConnection(actor["connection"]);
            Pid = Wide(actor["pid"]);
            Principal = Zero(activation["principal"]);
            Generation = Wide(activation["generation"]);
            TableName = V.String(actor["table_name"]);
            bool matchesWorkload = V.String(actor["workload_policy"]) == "fixed"
                ? JsonNode.DeepEquals(actor["workload"], activation["workload"])
                : actor["workload"] is null && activation["workload"] is not null;
            if (Wide(activation["realm"]) != Connection.Scope.Resource.Realm || V.Number(actor["connection"]!["principal"], 0) != Principal || Wide(activation["pid"]) != Pid ||
                !matchesWorkload ||
                !JsonNode.DeepEquals(actor["code"], activation["code"]) || activation["input"] != null)
                throw new ArgumentException("Activation does not match the actor");
        }
        public static ActorBinding Restore(string data)
        {
            var saved = ParseSaved(V.Text(data, 65536));
            B.Validate("BehaviorAction", V.Obj(("bind", saved)));
            return new(saved);
        }
    }

    public enum Step { Idle, Recovering, Committed, Blocked }
    public sealed record ActorProgress(bool Initialized, ulong NextTurn, ulong Completed, bool Blocked, bool Retired, string? Pending);
    public sealed record TurnSettlement(ActorBinding Actor, ulong ClaimTurn) : IRecovery
    {
        public string Save() => V.Obj(("binding", Actor.Wire()), ("claim_turn", Decimal(ClaimTurn))).ToJsonString(CatalogJson);
    }
    public sealed record InputRelease(ActorBinding Actor, ulong ClaimTurn) : IRecovery
    {
        public string Save() => V.Obj(("binding", Actor.Wire()), ("claim_turn", Decimal(ClaimTurn))).ToJsonString(CatalogJson);
    }
    public sealed partial class Client
    {
        public Task<Behavior> BindBehaviorAsync(ActorBinding binding, CancellationToken cancellation = default)
        {
            Owner(binding.Connection, binding.Principal);
            return worker.Invoke(bridge => {
                Result(bridge.StationCall(V.Obj(("bind", binding.Wire())), B.StationFamily.Behavior, false), "done");
                var session = new Behavior(this, binding);
                activeBehavior = session;
                return session;
            }, cancellation);
        }
        private Behavior? activeBehavior;
        internal Task<T> InBehavior<T>(Behavior session, Func<B,T> work, CancellationToken cancellation) =>
            worker.Invoke(bridge => ReferenceEquals(activeBehavior, session) ? work(bridge) : throw new TransitException(ErrorKind.Closed, "actor-binding"), cancellation);
    }

    public sealed class Behavior
    {
        private readonly Client client;
        public ActorBinding Binding { get; }
        internal Behavior(Client client, ActorBinding binding) { this.client = client; Binding = binding; }
        private T Apply<T>(B bridge, JsonObject action, IRecovery original, Func<JsonObject,T> decode)
        {
            JsonObject reply;
            try { reply = bridge.StationCall(action, B.StationFamily.Behavior, true); }
            catch (TransitException e) when (e.Kind == ErrorKind.UnknownOutcome) { throw new Uncertain(original, e); }
            try { return decode(reply); }
            catch (Exception e) { throw new Uncertain(original, e); }
        }
        private Task Command(string name, CancellationToken cancellation) =>
            client.InBehavior(this, b => Apply(b, V.Obj((name,V.Obj())), Binding, reply => Result(reply, "done")), cancellation);
        public Task BootstrapAsync(CancellationToken cancellation = default) => Command("bootstrap", cancellation);
        public Task RetryBlockedAsync(CancellationToken cancellation = default) => Command("retry_blocked", cancellation);
        public Task<ActorProgress> InspectAsync(CancellationToken cancellation = default) =>
            client.InBehavior(this, b => {
                var state = V.Object(Result(b.StationCall(V.Obj(("inspect", V.Obj())), B.StationFamily.Behavior, false), "state"));
                return new ActorProgress(V.Boolean(state["initialized"]), Wide(state["next_turn"]), Zero(state["completed"]),
                    V.Boolean(state["blocked"]), V.Boolean(state["retired"]), state["pending"]?.ToJsonString());
            }, cancellation);
        public Task<Position> ReleaseInputAsync(ulong claimTurn, CancellationToken cancellation = default)
        {
            var original = new InputRelease(Binding, Positive(claimTurn));
            return client.InBehavior(this, b => Apply(b, V.Obj(("release_input", Decimal(claimTurn))), original, reply => {
                var r = V.Object(Result(reply,"released"));
                var release = V.Object(r["release"]);
                var position = ParsePosition(r["accepted"]);
                var prior = ParsePosition(release["claim"]!["accepted"]);
                if (!JsonNode.DeepEquals(release["claim"]!["claim"]!["target"], Binding.Inbox) ||
                    !JsonNode.DeepEquals(release["operation"]!["scope"], Binding.Connection.Scope.Wire()) ||
                    V.Number(release["operation"]!["principal"]) != Binding.Principal ||
                    position.Partition != prior.Partition || position.NextLsn <= prior.NextLsn)
                    throw V.Incompatible("input-release");
                return position;
            }), cancellation);
        }
        public Task<Step> StepAsync(Action<BehaviorTurn> handler, FailurePolicy policy = FailurePolicy.BlockInput, CancellationToken cancellation = default)
        {
            ArgumentNullException.ThrowIfNull(handler);
            if (handler.GetInvocationList().Any(f => f.Method.GetCustomAttribute<AsyncStateMachineAttribute>() != null))
                throw new ArgumentException("Station handlers must complete synchronously");
            string failure = policy switch { FailurePolicy.BlockInput => "block_input", FailurePolicy.Stop => "stop", _ => throw new ArgumentOutOfRangeException(nameof(policy)) };
            return client.InBehavior(this, bridge => {
                var reply = Apply(bridge, V.Obj(("open", failure)), Binding, r => r);
                if (reply.ContainsKey("result")) return Variant<Step>(Result(reply, "result"));
                var turn = new BehaviorTurn(bridge, Binding, V.Object(Result(reply, "ready")));
                var original = new TurnSettlement(Binding, turn.ClaimTurn);
                try { handler(turn); }
                catch (Exception callback) {
                    try { Apply(bridge, V.Obj(("fail", turn.Scope.DeepClone())), original, r => Result(r, "result")); }
                    catch (Uncertain uncertain) {
                        uncertain.Data["StationCallback"] = callback;
                        throw;
                    }
                    throw;
                } finally { turn.Expire(); }
                return Apply(bridge, V.Obj(("finish", turn.Scope.DeepClone())), original, r => Variant<Step>(Result(r, "result")));
            }, cancellation);
        }
    }

    public sealed partial class BehaviorTurn
    {
        private readonly B bridge;
        private readonly int thread = Environment.CurrentManagedThreadId;
        private volatile bool active = true;
        private readonly ActorBinding binding;
        internal JsonNode Scope { get; }
        public Bytes Body { get; }
        public ulong ClaimTurn { get; }
        public string Kind { get; }
        public ulong Correlation { get; }
        public ulong? OriginPid { get; }
        internal BehaviorTurn(B bridge, ActorBinding binding, JsonObject input)
        {
            this.bridge = bridge; this.binding = binding;
            Scope = V.Object(input["scope"]);
            ClaimTurn = Wide(input["claim_turn"]);
            if (Zero(Scope["principal"]) != binding.Principal || Wide(Scope["generation"]) != binding.Generation ||
                ClaimTurn > Wide(Scope["turn"]) || !JsonNode.DeepEquals(input["source"]!["target"], binding.Inbox))
                throw V.Incompatible("behavior-delivery");
            Body = ReadBlob(input["input"], 65536);
            Kind = V.String(input["kind"]);
            Correlation = Zero(input["correlation"]);
            OriginPid = input["origin"]?["actor"]?["pid"] is {} pid ? Wide(pid) : null;
        }
        internal void Expire() => active = false;
        private JsonNode? Work(string tag, JsonNode? args, string result)
        {
            if (!active) throw new TransitException(ErrorKind.TurnExpired, "behavior-turn");
            if (thread != Environment.CurrentManagedThreadId) throw new TransitException(ErrorKind.Busy, "behavior-thread");
            var reply = bridge.StationCall(V.Obj(("apply", V.Obj(("scope", Scope.DeepClone()), ("work", V.Obj((tag, args)))))), B.StationFamily.Behavior, false);
            return Result(reply, result);
        }
        public Bytes? Get(byte[] key) => Work("get", Blob(key), "value") is {} value ? ReadBlob(value, 65536) : null;
        public void Put(byte[] key, byte[] value) => Work("put", V.Obj(("key", Blob(key)), ("value", Blob(value))), "done");
        public void Delete(byte[] key) => Work("delete", Blob(key), "done");
        public void Journal(byte[] entry) => Work("journal", Blob(entry), "done");
        public void Emit(byte[] body) => Work("emit", Blob(body), "done");
        public void Table(string sql, params (Logical.Descriptor Type, Logical.Atom Value)?[] parameters)
        {
            if (parameters.Length > 128) throw new ArgumentException("Too many parameters");
            var values = new JsonArray();
            foreach (var p in parameters)
                values.Add(p is {} value ? V.Obj(("type", Logical.TypeWire(value.Type)), ("atom", Logical.AtomWire(value.Value))) : null);
            Work("table", V.Obj(("sql", V.Text(sql, 65536)), ("parameters", values)), "done");
        }
        public IReadOnlyList<(Logical.Field Field, Logical.Cell Cell)>? ReadTable(params (Logical.Field Field, Logical.Cell Cell)[] key)
        {
            if (key.Length is 0 or > 128) throw new ArgumentException("Invalid key");
            var fields = new JsonArray();
            foreach (var item in key) fields.Add(V.Obj(("field", Logical.FieldWire(item.Field)), ("cell", Logical.CellWire(item.Cell))));
            var row = Work("read_table", fields, "row")?.AsArray();
            return row?.Select(v => (Logical.FieldFromWire(v!["field"]), Logical.CellFromWire(v["cell"]))).ToArray();
        }
        private static JsonObject Message(ActorBinding peer, byte[] payload) => V.Obj(("inbox", peer.Inbox.DeepClone()), ("pid", Decimal(peer.Pid)), ("payload", Blob(payload)));
        public void Cast(ActorBinding peer, byte[] payload) => Work("cast", Message(peer,payload), "done");
        public ulong Call(ActorBinding peer, byte[] payload, ulong? deadlineMs = null, ulong? observer = null) =>
            Wide(Work("call", V.Obj(("message", Message(peer,payload)), ("deadline_ms", deadlineMs is {} d ? Decimal(d) : null),
                ("observer", observer is {} o ? Decimal(o) : null)), "correlation"));
        public void Reply(ActorBinding peer, byte[] payload) => Work("reply", V.Obj(("inbox", peer.Inbox.DeepClone()), ("payload", Blob(payload))), "done");
        public void CancelWait(ulong correlation) => Work("cancel_wait", JsonValue.Create(Decimal(Positive(correlation))), "done");
    }
    private static JsonObject Blob(byte[] bytes)
    {
        ArgumentNullException.ThrowIfNull(bytes);
        if (bytes.Length > 65536) throw new ArgumentException("Station value exceeds its bound");
        return V.Obj(("base64", Convert.ToBase64String(bytes)));
    }
    private static Bytes ReadBlob(JsonNode? v, int bound)
    {
        string encoded = V.String(Fields(v,"base64")["base64"]);
        if (encoded.Length > (bound + 2) / 3 * 4) throw V.Incompatible("behavior-bytes");
        var bytes = Convert.FromBase64String(encoded);
        if (bytes.Length > bound) throw V.Incompatible("behavior-bytes");
        return new Bytes(bytes);
    }
}
