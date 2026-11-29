using Transit.Client;
using Transit.Station.Sdk;
using C = Transit.Station.Sdk.Catalog;

static void Check(bool result) { if (!result) throw new InvalidOperationException("Unexpected preparation evidence"); }
string phase = args[0], prefix = args[2];
var binding = C.ActorBinding.Restore(File.ReadAllText(prefix + ".binding"));
var credential = new Credential(binding.Connection.Scope.Resource.Realm, binding.Principal, prefix + ".seed");
await using var client = await C.Client.OpenAsync(new ClientConfig(new Uri(args[1]), Profile.NativeV1, timeoutMillis:30000), credential, binding.Connection);
var originals = new Dictionary<C.CaptureDeclaration,C.PreparationFailure>();
foreach (string protocol in new[]{"http","grpc"}) {
    string path = prefix + "." + protocol + ".";
    var declaration = C.CaptureDeclaration.Restore(File.ReadAllText(path+"capture"));
    if (phase=="refuse") {
        await client.CreateCaptureAsync(declaration);
        Check(await client.PreparationFailureAsync(declaration) == null);
        var request = new C.CaptureRequest(declaration, File.ReadAllText(path+"route"), null,
            new Bytes(File.ReadAllBytes(path+"metadata")),new Bytes(File.ReadAllBytes(path+"data")));
        for (int i=0;i<2;i++) {
            try { await client.PrepareCaptureMemberAsync(request,0); throw new InvalidOperationException("Expected refusal"); }
            catch (C.PreparationRefused error) { Check(error.Failure == await client.PreparationFailureAsync(declaration)); }
        }
    }
    var original = await client.PreparationFailureAsync(declaration) ?? throw new InvalidOperationException("Missing original");
    Check((string?)original.Diagnostic["cause"] == (protocol=="http" ? "InvalidHttpRequest" : "InvalidGrpcBatch"));
    originals.Add(declaration,original);
}
if (phase=="complete") {
    var session = await client.BindBehaviorAsync(binding);
    var step = C.Step.Recovering;
    for (int i=0;i<16 && step==C.Step.Recovering;i++) {
        step=await session.StepAsync(turn => {
            foreach (var pair in originals) Check(turn.CompletePreparation(pair.Key)==pair.Value);
            turn.Put("handled"u8.ToArray(),"not_dispatched"u8.ToArray());
        });
    }
    Check(step==C.Step.Committed);
}
