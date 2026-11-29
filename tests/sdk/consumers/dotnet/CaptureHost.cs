using System.Buffers.Binary;
using System.Text;
using Transit.Client;
using Transit.Station.Sdk;
using C = Transit.Station.Sdk.Catalog;

static void Check(bool value) { if (!value) throw new InvalidOperationException("Installed Exchange assertion failed"); }
static async Task Rejected(Func<Task> action)
{
    try { await action(); }
    catch (TransitException e) when (e.Kind != ErrorKind.UnknownOutcome) { return; }
    throw new InvalidOperationException("Foreign capture evidence accepted");
}
static IReadOnlyList<Bytes> Frames(byte[] buffer, int at)
{
    var result = new List<Bytes>();
    while (at < buffer.Length) {
        int length = BinaryPrimitives.ReadInt32LittleEndian(buffer.AsSpan(at, 4));
        at += 4;
        Check(length >= 0 && length <= buffer.Length - at);
        result.Add(new Bytes(buffer.AsSpan(at, length).ToArray()));
        at += length;
    }
    return result;
}

string phase = args[0], url = args[1], prefix = args[2];
string PathFor(string suffix) => prefix + "." + suffix;
string Text(string suffix) => File.ReadAllText(PathFor(suffix));
Bytes Read(string suffix) => new(File.ReadAllBytes(PathFor(suffix)));
var binding = C.ActorBinding.Restore(Text("binding"));
var capture = C.CaptureDeclaration.Restore(Text("c-declaration"));
bool http = capture.Protocol == C.ExchangeProtocol.Http;
bool replay = phase == "replay";
ulong principal = replay ? ulong.Parse(args[6]) : binding.Principal;
Check(!replay || principal != binding.Principal);
var resource = binding.Connection.Scope.Resource;
var identity = new Credential(resource.Realm, principal, PathFor(replay ? "c-reader-seed" : "seed"));
var config = new ClientConfig(new Uri(url), Profile.NativeV1, timeoutMillis: 10000);
await using var client = await C.Client.OpenAsync(config, identity, binding.Connection);
uint status = uint.Parse(Text("status").Trim());

if (phase == "attempts") {
    await client.CreateCaptureAsync(capture);
    await client.ConfigureCaptureAttemptsAsync(capture, 2);
    return;
}
if (phase == "followup") {
    var child = C.CaptureDeclaration.Restore(Text("child"));
    C.CaptureRequest Request(C.CaptureDeclaration declaration) =>
        new(declaration, Text("c-route"), Read("c-trust"), Read("metadata"), Read("batch"));
    var parent = Request(capture);
    var next = Request(child);
    var link = await client.FollowupCaptureAsync(parent, C.CaptureReason.Retry, next);
    Check(link.Ordinal == 2 && link.Root == link.Parent && link.Root != link.Child);
    Check(link == await client.FollowupCaptureAsync(parent, C.CaptureReason.Retry, next));
    return;
}
if (replay) {
    await Rejected(async () => { await using var wrong = await client.OpenReplayAsync(capture.Replay(new Bytes(new byte[32]))); });
    var reference = C.ReplayReference.Restore(capture.Replay(Read("c-chain")).Save());
    await using var reader = await client.OpenReplayAsync(reference);
    var expected = Frames(Read("expected").Copy(), 0);
    using var bytes = new MemoryStream();
    int messages = 0;
    for (uint i = 0; i < reader.Coverage.Members; i++) {
        var member = (C.ExchangeMember)await reader.ReadAsync();
        Check(member.Protocol == capture.Protocol && member.Ordinal == i);
        if (http && member.Kind == "request_head") Check(Encoding.UTF8.GetString(member.Data.Copy()).Contains("{{secrets.peer@1}}"));
        if (member.Kind == "response_message") messages++;
        if (member.Kind == "response_body") bytes.Write(member.Data.Copy());
    }
    var terminal = (C.ExchangeCompletion)await reader.ReadAsync();
    Check(terminal.Status == status && terminal.Coverage == reader.Coverage && reader.Completion == terminal);
    Check(messages == (http ? 0 : expected.Count) && bytes.ToArray().SequenceEqual(expected.SelectMany(v => v.Copy())));
    await Rejected(async () => { await reader.ReadAsync(); });
    return;
}

bool prepare = phase == "prepare";
Check(prepare || phase == "complete");
if (prepare) {
    Bytes encoded, data;
    if (http) {
        var header = new Http.Header("Authorization", new Http.Piece[] { new Http.Literal("Bearer "), new Http.SecretRef("peer", 1) });
        var request = new Http.Request(Http.Method.Post, new[] { new Http.Literal("/committed") }, new[] { header });
        var body = Read("c-body");
        var prepared = await Http.PrepareAsync(resource, ulong.Parse(args[3]), request, body.Copy(),
            new Http.Options(ulong.Parse(args[4]), ulong.Parse(args[5]), 1));
        Check(prepared.Body.Equals(body));
        encoded = prepared.Metadata;
        data = prepared.Body;
    } else {
        var method = new Grpc.Method(Text("c-method"), Grpc.Shape.Unary, Read("c-descriptor"));
        var request = new Grpc.Request(method, new[] {
            new Grpc.Metadata("authorization", new Grpc.SecretRef("peer",1)),
            new Grpc.Metadata("x-original-bin", new Grpc.Literal(new Bytes(new byte[] {0,255,128})))
        });
        var batch = Read("batch");
        var prepared = await Grpc.PrepareAsync(resource, ulong.Parse(args[3]), request, Frames(batch.Copy(), 8),
            new Grpc.Options(ulong.Parse(args[4]), ulong.Parse(args[5]), 1));
        Check(prepared.Batch.Equals(batch));
        encoded = prepared.Metadata;
        data = prepared.Batch;
    }
    Check(encoded.Equals(Read("metadata")));
    C.CaptureRequest Proposal(Bytes trust) => new(capture, Text("c-route"), trust, encoded, data);
    await client.CreateCaptureAsync(capture);
    await Rejected(() => client.PrepareCaptureMemberAsync(Proposal(new Bytes(new byte[32])),0));
    var original = Proposal(Read("c-trust"));
    Bytes? declaration = null;
    bool last = false;
    for (uint ordinal = 0; ordinal < capture.MaxMembers; ordinal++) {
        var receipt = await client.PrepareCaptureMemberAsync(original, ordinal);
        Check(receipt.Ordinal == ordinal && receipt == await client.PrepareCaptureMemberAsync(original, ordinal));
        declaration ??= receipt.Declaration;
        Check(receipt.Declaration.Equals(declaration));
        if (receipt.Last) { last = true; break; }
    }
    Check(last);
}
var session = await client.BindBehaviorAsync(binding);
var step = C.Step.Recovering;
for (int i = 0; i < 16 && step == C.Step.Recovering; i++) {
    step = await session.StepAsync(turn => {
        if (prepare) {
            if (http) {
                byte[] value = new byte[1024];
                Array.Fill(value, (byte)255);
                foreach (string key in new[] { "one", "two", "three", "four", "five" }) turn.Put(Encoding.UTF8.GetBytes(key), value);
            }
            turn.FreezeRequest(capture);
            turn.Journal(Encoding.UTF8.GetBytes("capture request"));
        } else {
            var outcome = turn.CompleteCaller(capture);
            if (http) turn.Put("http-result"u8.ToArray(), "observed"u8.ToArray());
            Check(outcome.Disposition == C.CaptureDisposition.Observed && outcome.Effect > 0 && outcome.Attempt > 0);
            Check(outcome.Coverage.Members > 0 && outcome.Terminal?.Code == status + (http ? 0u : 1u));
            Check(outcome.Coverage.Chain == Convert.ToHexString(Read("c-chain").Copy()).ToLowerInvariant());
        }
    });
}
Check(step == C.Step.Committed);
