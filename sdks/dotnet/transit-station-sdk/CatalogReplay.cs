using System.Text.Json.Nodes;
using Transit.Client;
using V = Transit.Client.Internal.Value;
using B = Transit.Station.Sdk.Internal.Bridge;

namespace Transit.Station.Sdk;

public static partial class Catalog
{
    public enum ReplayPolicy { Captured, RequireUnredacted }
    public enum ExchangeProtocol { Http, Grpc }
    public sealed class ReplayReference : SavedValue
    {
        public string Chain { get; }
        private ReplayReference(JsonObject saved) : base(saved)
        {
            Current(V.String(saved["capture"]!["definition"]));
            Chain = V.String(saved["chain"]);
            if (Chain.Length != 64 || Chain.Any(c => !(c is >= '0' and <= '9' or >= 'a' and <= 'f')))
                throw new ArgumentException("Invalid Exchange chain");
            B.Validate("ReplayAction", Open(ReplayPolicy.Captured));
        }
        public static ReplayReference Restore(string data) => new(Fields(ParseSaved(V.Text(data, 16384)), "capture", "chain"));
        internal JsonObject Open(ReplayPolicy policy)
        {
            var r = Wire();
            r["policy"] = policy switch { ReplayPolicy.Captured => "captured", ReplayPolicy.RequireUnredacted => "require_unredacted", _ => throw new ArgumentOutOfRangeException(nameof(policy)) };
            return V.Obj(("open", r));
        }
    }
    public sealed record Coverage(uint Members, ulong Bytes, string Chain)
    {
        internal static Coverage Parse(JsonNode? value) => new(Small(value!["members"]), Zero(value["bytes"]), V.String(value["chain"]));
    }
    public abstract record ReplayItem;
    public sealed record ExchangeMember(uint Ordinal, ExchangeProtocol Protocol, string Kind, Bytes Data) : ReplayItem;
    public sealed record ExchangeCompletion(ExchangeProtocol Protocol, uint Status, Coverage Coverage) : ReplayItem;
    public sealed partial class Client
    {
        internal Task<T> ReplayWork<T>(Func<B,T> work) => worker.Invoke(work);
        public Task<ReplayReader> OpenReplayAsync(ReplayReference reference, ReplayPolicy policy = ReplayPolicy.Captured, CancellationToken cancellation = default)
        {
            cancellation.ThrowIfCancellationRequested();
            return ReplayWork(b => {
                var opened = V.Object(Result(b.StationCall(reference.Open(policy), B.StationFamily.Replay, false),"opened"));
                var scope = Decimal(Wide(opened["scope"]));
                try {
                    var coverage = Coverage.Parse(opened["coverage"]);
                    if (coverage.Chain != reference.Chain) throw V.Incompatible("exchange-chain");
                    return new ReplayReader(this, scope, coverage);
                } catch {
                    b.StationCall(V.Obj(("close", scope)), B.StationFamily.Replay, false);
                    throw;
                }
            });
        }
    }
    public sealed class ReplayReader : IAsyncDisposable
    {
        private readonly Client client;
        private readonly string scope;
        private bool closed;
        private bool failed;
        private uint ordinal;
        private ulong bytes;
        private ExchangeProtocol? protocol;
        private ExchangeCompletion? completion;
        public Coverage Coverage { get; }
        public ExchangeCompletion? Completion => Volatile.Read(ref completion);
        internal ReplayReader(Client client, string scope, Coverage coverage) { this.client = client; this.scope = scope; Coverage = coverage; }
        public Task<ReplayItem> ReadAsync(CancellationToken cancellation = default)
        {
            cancellation.ThrowIfCancellationRequested();
            return client.ReplayWork<ReplayItem>(bridge => {
                if (closed || failed || completion != null) throw new TransitException(ErrorKind.Closed, "exchange-reader");
                try { return Next(bridge); }
                catch { failed = true; throw; }
            });
        }
        private ReplayItem Next(B bridge)
        {
            var reply = bridge.StationCall(V.Obj(("next", scope)), B.StationFamily.Replay, false);
            string tag = Tag(reply);
            var item = V.Object(reply[tag]);
            var payload = V.Object(item[tag == "member" ? "kind" : "terminal"]);
            string wireProtocol = Tag(payload);
            ExchangeProtocol seen = wireProtocol switch { "http" => ExchangeProtocol.Http, "grpc" => ExchangeProtocol.Grpc, _ => throw V.Incompatible("exchange-protocol") };
            if (protocol.HasValue && seen != protocol.Value) throw V.Incompatible("exchange-protocol-changed");
            if (tag == "member") {
                var value = ReadBlob(item["bytes"], 16384);
                ulong next = checked(bytes + (ulong)value.Length);
                if (Small(item["ordinal"]) != ordinal || ordinal >= Coverage.Members || next > Coverage.Bytes)
                    throw V.Incompatible("exchange-member-coverage");
                var member = new ExchangeMember(ordinal,seen,V.String(payload[wireProtocol]),value);
                bytes = next; ordinal++; protocol = seen;
                return member;
            }
            uint status = Small(payload[wireProtocol]!["status"]);
            if (tag != "complete" || Coverage.Parse(item["coverage"]) != Coverage || bytes != Coverage.Bytes || ordinal != Coverage.Members ||
                (seen == ExchangeProtocol.Grpc ? status > 16 : status is < 200 or > 599)) throw V.Incompatible("exchange-completion");
            return completion = new ExchangeCompletion(seen,status,Coverage);
        }
        public async ValueTask DisposeAsync() => await client.ReplayWork(bridge => {
            if (!closed) {
                Result(bridge.StationCall(V.Obj(("close", scope)), B.StationFamily.Replay, false), "closed");
                closed = true;
            }
            return true;
        }).ConfigureAwait(false);
    }
}
