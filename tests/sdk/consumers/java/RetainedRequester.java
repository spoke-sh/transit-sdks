import com.google.gson.*;
import io.transit.client.*;
import io.transit.sdk.station.*;
import java.math.BigInteger;
import java.net.URI;
import java.nio.file.Path;
import java.util.*;

public final class RetainedRequester {
    private RetainedRequester() {}
    private static String value(JsonObject obj, String name) { return obj.get(name).getAsString(); }
    private static Bytes digest(JsonObject obj,String name) { return new Bytes(HexFormat.of().parseHex(value(obj,name))); }
    public static void main(String[] args) throws Exception {
        var input = new Gson().fromJson(new String(System.in.readAllBytes(),java.nio.charset.StandardCharsets.UTF_8), JsonObject.class);
        var config = input.getAsJsonObject("config");
        var c=config.getAsJsonObject("connection"); var scope=c.getAsJsonObject("scope");
        var realm=scope.get("realm").getAsLong();
        var resource=new ResourceRef(realm,scope.get("resource").getAsLong());
        var connection=new Catalog.Connection(new Catalog.Scope(resource,scope.get("catalog").getAsBigInteger()),c.get("audience").getAsLong(),
            c.get("branch").getAsBigInteger(),c.get("role").isJsonNull()?Optional.empty():Optional.of(c.get("role").getAsLong()));
        var credential=new Credential(realm,c.get("principal").getAsLong(),Path.of(value(config,"seed")));
        var nativeConfig=new ClientConfig(URI.create(value(config,"url")),ClientConfig.Profile.NATIVE_V1,30000,null);
        var output=new JsonObject();
        try(var client=new Retained.Client(nativeConfig,credential,connection,URI.create(value(config,"result")))) {
            if(input.has("action") && value(input,"action").equals("prepare_select")) {
                var ids = input.getAsJsonObject("operations");
                var operations = new Retained.SelectOperations(ids.get("job").getAsBigInteger(),ids.get("pin").getAsBigInteger(),
                    ids.has("release") ? ids.get("release").getAsBigInteger() : null,ids.get("append").getAsBigInteger());
                var work = client.prepareSelect(input.get("queue").toString(),input.get("source").toString(),value(input,"sql"),
                    input.getAsJsonArray("parameters").asList().stream().map(v -> Optional.<Logical.Atom>of(new Logical.BooleanValue(v.getAsBoolean()))).toList(),operations).join();
                var ref = work.reference();
                var auth = new JsonObject();
                auth.addProperty("database",ref.database().toString()); auth.addProperty("schema",ref.schema().toString()); auth.addProperty("table",ref.objectId().toString());
                var source = new JsonObject();
                source.add("slot",new Gson().fromJson(ref.slot(),JsonObject.class)); source.add("authority",auth); source.addProperty("kind",ref.kind().name().toLowerCase(java.util.Locale.ROOT));
                output.addProperty("saved",work.save()); output.add("reference",source);
            } else if(input.has("signed")) {
                var result=client.send(Retained.Prepared.restore(value(input,"signed"))).join();
                if(result instanceof Retained.Phase phase) output.addProperty("phase",phase.name().toLowerCase(Locale.ROOT));
                else if(result instanceof Retained.Page page) {
                    var cursor=page.cursor(); var next=new JsonObject();
                    next.addProperty("index",cursor.index().toString()); next.addProperty("rows",cursor.rows().toString());
                    next.addProperty("done",cursor.done()); next.addProperty("previous",HexFormat.of().formatHex(cursor.previous().copy()));
                    next.addProperty("basis",HexFormat.of().formatHex(cursor.source().orElseThrow().basis().copy()));
                    next.addProperty("schema",HexFormat.of().formatHex(cursor.source().orElseThrow().schema().copy()));
                    var commitments=new JsonArray();
                    for (var member : page.commitments()) commitments.add(HexFormat.of().formatHex(member.copy()));
                    output.add("commitments",commitments);
                    output.add("cursor",next); output.addProperty("arrow",Base64.getEncoder().encodeToString(page.arrow().copy()));
                    output.addProperty("count",page.rows()); output.addProperty("total",page.total().map(BigInteger::toString).orElse(null));
                } else throw new AssertionError(result);
            } else {
                var r=input.getAsJsonObject("reference"); var a=r.getAsJsonObject("authority");
                var ref=new Retained.Reference(r.get("slot").toString(),a.get("database").getAsBigInteger(),a.get("schema").getAsBigInteger(),a.get("table").getAsBigInteger(),
                    r.has("kind") ? Retained.Kind.valueOf(value(r,"kind").toUpperCase(Locale.ROOT)) : Retained.Kind.TABLE);
                if(value(input,"action").equals("publish_select")) {
                    var receipt = client.publishSelect(new Retained.SelectPublication(value(input,"saved"),ref)).join();
                    output.addProperty("operation",receipt.operation().toString()); output.addProperty("first",receipt.first().toString()); output.addProperty("next",receipt.next().toString());
                    var position = new JsonObject();
                    position.addProperty("partition",receipt.accepted().partition().toString()); position.addProperty("next_lsn",receipt.accepted().nextLsn().toString());
                    output.add("accepted",position);
                    System.out.println(output);
                    return;
                }
                var cursor=Retained.Cursor.start();
                if(input.has("cursor") && !input.get("cursor").isJsonNull()) {
                    var v=input.getAsJsonObject("cursor");
                    cursor=new Retained.Cursor(v.get("index").getAsBigInteger(),v.get("rows").getAsBigInteger(),digest(v,"previous"),v.get("done").getAsBoolean(),
                        Optional.of(new Retained.Source(digest(v,"basis"),digest(v,"schema"))));
                }
                Retained.Prepared work;
                if ("cancel".equals(value(input,"action"))) {
                    work = client.prepareCancel(ref).join();
                } else if (r.has("secondary") && !r.get("secondary").isJsonNull()) {
                    var b = r.getAsJsonObject("secondary");
                    var second = new Retained.Reference(ref.slot(),b.get("database").getAsBigInteger(),b.get("schema").getAsBigInteger(),b.get("table").getAsBigInteger(),Retained.Kind.KV);
                    work = ("status".equals(value(input,"action")) ? client.prepareStatus(ref,Optional.of(second)) : client.prepareReadPair(ref,second,cursor)).join();
                } else {
                    work = ("status".equals(value(input,"action")) ? client.prepareStatus(ref,Optional.empty()) : client.prepareRead(ref,cursor)).join();
                }
                output.addProperty("signed",work.save());
            }
        }
        System.out.println(output);
    }
}
