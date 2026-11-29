using System.Text.Json.Nodes;
using Transit.Client;
using Transit.Station.Sdk;

namespace Transit.Sdk.Examples;

public static class CounterMain
{
    public static async Task Main(string[] args)
    {
        if (args.Length is not (2 or 4) || (args.Length == 4 && args[2] != "--commits")) throw new ArgumentException("CONFIG service|requester|table [--commits COUNT]");
        int remaining = args.Length == 4 ? int.Parse(args[3], System.Globalization.CultureInfo.InvariantCulture) : 1;
        if (remaining < 1) throw new ArgumentException("Commit count must be positive");
        byte[] bytes = new byte[131073]; int size = 0;
        await using (FileStream input = File.OpenRead(args[0])) {
            while (size < bytes.Length) { int read = await input.ReadAsync(bytes.AsMemory(size)); if (read == 0) break; size += read; }
        }
        if (size > 131072) throw new ArgumentException("Configuration exceeds its bound");
        JsonObject cfg = JsonNode.Parse(bytes.AsSpan(0, size))!.AsObject();
        var binding = Catalog.ActorBinding.Restore(cfg["binding"]!.ToJsonString());
        var peer = Catalog.ActorBinding.Restore(cfg["peer_binding"]!.ToJsonString());
        ClientConfig config = new(new Uri(cfg["url"]!.GetValue<string>()), Profile.NativeV1);
        Credential credential = new(binding.Connection.Scope.Resource.Realm, binding.Principal, cfg["seed_file"]!.GetValue<string>());
        Action<Catalog.BehaviorTurn,Catalog.ActorBinding> handler = args[1] switch {
            "service" => Handlers.Counter, "requester" => Handlers.Requester, "table" => Handlers.TableService, _ => throw new ArgumentException("Unknown application role")
        };
        await using var client = await Catalog.Client.OpenAsync(config, credential, binding.Connection);
        var session = await client.BindBehaviorAsync(binding);
        await session.BootstrapAsync();
        while (remaining > 0) {
            switch (await session.StepAsync(turn => handler(turn,args[1] == "table" ? binding : peer))) {
                case Catalog.Step.Committed:
                    Console.WriteLine(new JsonObject { ["completed"] = (await session.InspectAsync()).Completed }.ToJsonString());
                    remaining--;
                    break;
                case Catalog.Step.Idle: await Task.Delay(20); break;
                case Catalog.Step.Recovering: break;
                default: throw new InvalidOperationException("Counter input blocked");
            }
        }
    }
}
