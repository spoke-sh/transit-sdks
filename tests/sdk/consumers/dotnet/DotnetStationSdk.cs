using System.Text;
using System.Text.Json.Nodes;
using Transit.Client;
using Transit.Station.Sdk;
using C = Transit.Station.Sdk.Catalog;
using L = Transit.Station.Sdk.Logical;

static void Check(bool ok) { if (!ok) throw new InvalidOperationException("Installed .NET behavior assertion failed"); }
string scenario = args[0];
var binding = C.ActorBinding.Restore(await File.ReadAllTextAsync(args[3]));
Check(C.ActorBinding.Restore(binding.Save()).Equals(binding));
var credential = new Credential(binding.Connection.Scope.Resource.Realm, binding.Principal, args[2]);
var config = new ClientConfig(new Uri(args[1]), Profile.NativeV1, timeoutMillis: 10000);
HashSet<string> nativeImages;
await using (var raw = await Transit.Client.Client.OpenAsync(config))
await using (var client = await C.Client.OpenAsync(config, credential, binding.Connection))
{
    nativeImages = NativeLifetime.Mappings();
    Check(nativeImages.Count == 2);

    var session = await client.BindBehaviorAsync(binding);
    Check((await session.InspectAsync()).Completed == 0);
    byte[] body = scenario == "large" ? Enumerable.Repeat((byte)255, 1024).ToArray() : Enumerable.Range(0,128).Select(i => (byte)(i * 31 + 7)).ToArray();
    C.BehaviorTurn? expired = null;
    var failure = new InvalidOperationException("deliberate callback failure");
    void Handle(C.BehaviorTurn turn)
    {
        Check(expired is null && turn.Kind == "cast" && turn.Body.Copy().SequenceEqual(body));
        expired = turn;
        Task.Run(() => {
            try { turn.Put("other"u8.ToArray(), body); throw new InvalidOperationException("Detached write accepted"); }
            catch (TransitException e) when (e.Kind == ErrorKind.Busy) { }
        }).GetAwaiter().GetResult();
        Check(turn.Get("value"u8.ToArray()) == null);
        foreach (var key in scenario == "large" ? new[] {"value","two","three","four","five","six"} : new[] {"value"})
            turn.Put(Encoding.UTF8.GetBytes(key), body);
        Check(turn.Get("value"u8.ToArray())!.Copy().SequenceEqual(body));
        if (scenario == "dispatch") Environment.Exit(86);
        var type = new L.Scalar(L.ScalarKind.Int64);
        var field = new L.Field("id", type);
        var atom = new L.Signed(42);
        var cell = new L.Present(atom);
        Check(turn.ReadTable((field,cell)) is null);
        turn.Table($"INSERT INTO {binding.TableName} (id) VALUES ($1)", (type,atom));
        Check(turn.ReadTable((field,cell))!.Single() == (field,cell));
        if (scenario is "decision" or "exception") {
            foreach (byte number in new byte[] {13,14}) {
                byte[] id = Enumerable.Repeat(number,16).ToArray();
                Check(turn.ReadDocument(id) == null);
                var change = JsonNode.Parse("""{"causal":{"replica":"2a2a2a2a2a2a2a2a2a2a2a2a2a2a2a2a","sequence":"1","edits":[{"object":{"replica":"00000000000000000000000000000000","sequence":"0","ordinal":0},"field":"status","observed":[],"value":{"string":"handled"}}]}}""")!.AsObject();
                var proposal = C.DocumentProposal.Create(id,1,0,change);
                if (number == 13) turn.ChangeDocument(proposal);
                else turn.WriteDocument(proposal.PrepareAsync().GetAwaiter().GetResult());
                var head = turn.ReadDocument(id)!;
                Check(head.Id.Copy().SequenceEqual(id) && head.Revision == 1 && head.DeletedRevision == null);
                if (number == 14) {
                    turn.DeleteDocument(head);
                    Check(turn.ReadDocument(id)!.DeletedRevision == 2);
                }
            }
        }
        turn.Journal("handled"u8.ToArray());
        turn.Emit(body);
        if (scenario is "stop" or "exception") throw failure;
        if (scenario == "poison") {
            try { turn.Get(new byte[1025]); throw new InvalidOperationException("Oversized key accepted"); }
            catch (TransitException e) when (e.Code == "TablePayloadTooLarge") { }
        }
    }
    var result = C.Step.Recovering;
    try {
        for (int i = 0; result == C.Step.Recovering && i < 16; ++i)
            result = await session.StepAsync(Handle, scenario == "stop" ? FailurePolicy.Stop : FailurePolicy.BlockInput);
    } catch (C.Uncertain e) when (scenario == "stop") {
        Check(e.Original is C.TurnSettlement original && original.Actor.Equals(binding) && original.ClaimTurn == expired!.ClaimTurn);
        Check(ReferenceEquals(e.Data["StationCallback"], failure));
    } catch (InvalidOperationException e) when (ReferenceEquals(e, failure) && scenario is "exception" or "stop") {}
    var progress = await session.InspectAsync();
    Check(expired != null);
    if (scenario is "stop" or "exception" or "poison") {
        Check(progress.Completed == 0 && (scenario == "stop" ? progress.Pending != null : progress.Blocked));
        if (scenario == "poison") Check(result == C.Step.Blocked);
    } else Check(result == C.Step.Committed && progress.Completed == 1);
    if (scenario == "large") Check(await session.ReleaseInputAsync(expired!.ClaimTurn) == await session.ReleaseInputAsync(expired.ClaimTurn));
    try { expired!.Put("late"u8.ToArray(),body); throw new Exception("Expired write accepted"); }
    catch (TransitException e) when (e.Kind == ErrorKind.TurnExpired) { }
}
NativeLifetime.Retained(nativeImages);
