using Transit.Client;
using Transit.Station.Sdk;
using C = Transit.Station.Sdk.Catalog;
using L = Transit.Station.Sdk.Logical;

namespace Transit.Sdk.Examples;

public static class Handlers
{
    private static TransitException Unexpected() => new(ErrorKind.Handler, "unexpected-example-message");
    public static void Counter(C.BehaviorTurn turn, C.ActorBinding peer)
    {
        ulong total = turn.Get("total"u8.ToArray()) is {} saved ? Codecs.U64.Decode(saved.Copy()) : 0;
        switch (turn.Kind, Codecs.Counter.Decode(turn.Body.Copy())) {
            case ("cast", Add add):
                turn.Put("total"u8.ToArray(), Codecs.U64.Encode(checked(total + add.Value))); break;
            case ("call", Read) when turn.OriginPid == peer.Pid:
                turn.Reply(peer, Codecs.Reply.Encode(new Total(total))); break;
            default: throw Unexpected();
        }
    }
    public static void Requester(C.BehaviorTurn turn, C.ActorBinding peer)
    {
        switch (turn.Kind, Codecs.Requester.Decode(turn.Body.Copy())) {
            case ("cast", Start) when turn.Get("request"u8.ToArray()) == null:
                ulong id = turn.Call(peer, Codecs.Counter.Encode(new Read()));
                turn.Put("request"u8.ToArray(), Codecs.U64.Encode(id)); break;
            case ("reply", Total reply) when turn.OriginPid == peer.Pid:
                var saved = turn.Get("request"u8.ToArray()) ?? throw Unexpected();
                if (Codecs.U64.Decode(saved.Copy()) != turn.Correlation) throw Unexpected();
                turn.Put("observed"u8.ToArray(), Codecs.U64.Encode(reply.Value)); break;
            default: throw Unexpected();
        }
    }
    private static (L.Descriptor,L.Atom)? Parameter(long? n) => n is {} v ? (new L.Scalar(L.ScalarKind.Int64), new L.Signed(v)) : null;
    public static void TableService(C.BehaviorTurn turn, C.ActorBinding binding)
    {
        if (turn.Kind != "cast") throw Unexpected();
        string name = "\"" + binding.TableName.Replace("\"", "\"\"") + "\"";
        switch (Codecs.QueryService.Decode(turn.Body.Copy())) {
            case Insert i: turn.Table($"INSERT INTO {name} (id, value) VALUES ($1, $2)", Parameter(i.Key), Parameter(i.Value)); break;
            case Update u: turn.Table($"UPDATE {name} SET value = $2 WHERE id = $1", Parameter(u.Key), Parameter(u.Value)); break;
            case Delete d: turn.Table($"DELETE FROM {name} WHERE id = $1", Parameter(d.Key)); break;
            default: throw Unexpected();
        }
    }
}
