using System.Globalization;
using System.Text.Json.Nodes;
using Transit.Client;
using Transit.Station.Sdk;
using C = Transit.Station.Sdk.Catalog;

static ulong Decimal(JsonNode? n) => ulong.Parse(n!.GetValue<string>(),CultureInfo.InvariantCulture);
static string Text(JsonNode? n) => n!.GetValue<string>();
static Bytes Digest(JsonNode? n) => new(Convert.FromHexString(Text(n)));
static string Hex(Bytes b) => Convert.ToHexString(b.Copy()).ToLowerInvariant();
static string Number(ulong n) => n.ToString(CultureInfo.InvariantCulture);
var input=JsonNode.Parse(await Console.In.ReadToEndAsync())!;
var config=input["config"]!;
var c=config["connection"]!;
var scope=c["scope"]!;
var realm=scope["realm"]!.GetValue<ulong>();
var connection=new C.Connection(new C.Scope(new ResourceRef(realm,scope["resource"]!.GetValue<ulong>()),Decimal(scope["catalog"])),c["audience"]!.GetValue<ulong>(),Decimal(c["branch"]),c["role"]?.GetValue<ulong>());
var credential=new Credential(realm,c["principal"]!.GetValue<ulong>(),Text(config["seed"]));
await using var client=await C.RetainedClient.OpenAsync(new ClientConfig(new Uri(Text(config["url"])),Profile.NativeV1,30000),credential,connection,new Uri(Text(config["result"])));
var output=new JsonObject();
if(input["action"]?.GetValue<string>() == "prepare_select") {
    var ids = input["operations"]!;
    var operations = new C.SelectOperations(Decimal(ids["job"]),Decimal(ids["pin"]),ids["release"] is null ? null : Decimal(ids["release"]),Decimal(ids["append"]));
    var work = await client.PrepareSelectAsync(input["queue"]!.ToJsonString(),input["source"]!.ToJsonString(),Text(input["sql"]),
        input["parameters"]!.AsArray().Select(v => (Logical.Atom?)new Logical.BooleanValue(v!.GetValue<bool>())).ToArray(),operations);
    var reference = work.Reference;
    output["saved"] = work.Save();
    output["reference"] = new JsonObject { ["slot"]=JsonNode.Parse(reference.Slot),["kind"]=reference.Kind.ToString().ToLowerInvariant(),["authority"]=new JsonObject {
        ["database"]=Number(reference.Database),["schema"]=Number(reference.Schema),["table"]=Number(reference.ObjectId) } };
} else if(input["signed"] is {} signed){
    var reply=await client.SendAsync(C.RetainedWork.Restore(Text(signed)));
    if(reply is C.RetainedDecision decision) output["phase"]=decision.Phase.ToString().ToLowerInvariant();
    else if(reply is C.RetainedPage page) {
        var cursor=page.Cursor;
        output["cursor"]=new JsonObject{["index"]=Number(cursor.Index),["rows"]=Number(cursor.Rows),["done"]=cursor.Done,
            ["previous"]=Hex(cursor.Previous),["basis"]=Hex(cursor.Source!.Basis),["schema"]=Hex(cursor.Source.Schema)};
        output["count"]=page.Rows; output["total"]=page.Total is {} t ? Number(t):null;
        var commitments = new JsonArray();
        foreach (var member in page.Commitments) commitments.Add(Hex(member));
        output["commitments"]=commitments;
        output["arrow"]=Convert.ToBase64String(page.Arrow.Copy());
    } else throw new InvalidOperationException("Unexpected query response");
}else{
    var r=input["reference"]!; var a=r["authority"]!;
    var reference=new C.RetainedReference(r["slot"]!.ToJsonString(),Decimal(a["database"]),Decimal(a["schema"]),Decimal(a["table"]),r["kind"] is {} kind ? Enum.Parse<C.RetainedKind>(Text(kind),true) : C.RetainedKind.Table);
    if(Text(input["action"]) == "publish_select") {
        var receipt = await client.PublishSelectAsync(new C.SelectPublication(Text(input["saved"]),reference));
        output = new JsonObject { ["operation"]=Number(receipt.Operation),["first"]=Number(receipt.First),["next"]=Number(receipt.Next),
            ["accepted"]=new JsonObject { ["partition"]=Number(receipt.Accepted.Partition),["next_lsn"]=Number(receipt.Accepted.NextLsn) } };
        Console.WriteLine(output.ToJsonString());
        return;
    }
    var cursor=input["cursor"] is {} prev ? new C.RetainedCursor(Decimal(prev["index"]),Decimal(prev["rows"]),Digest(prev["previous"]),prev["done"]!.GetValue<bool>(),new(Digest(prev["basis"]),Digest(prev["schema"]))):C.RetainedCursor.Start();
    C.RetainedWork work;
    if (Text(input["action"])=="cancel") work=await client.PrepareCancelAsync(reference);
    else if (r["secondary"] is {} b) {
        var second=new C.RetainedReference(reference.Slot,Decimal(b["database"]),Decimal(b["schema"]),Decimal(b["table"]),C.RetainedKind.Kv);
        work=Text(input["action"])=="status" ? await client.PrepareStatusAsync(reference,second) : await client.PrepareReadPairAsync(reference,second,cursor);
    } else work=Text(input["action"])=="status" ? await client.PrepareStatusAsync(reference) : await client.PrepareReadAsync(reference,cursor);
    output["signed"]=work.Data;
}
Console.WriteLine(output.ToJsonString());
