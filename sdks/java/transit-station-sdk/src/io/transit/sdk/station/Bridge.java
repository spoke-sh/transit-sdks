package io.transit.sdk.station;

import com.google.gson.*;
import io.transit.client.*;
import io.transit.client.internal.*;
import static io.transit.client.internal.Values.*;
import java.nio.file.Path;
import java.util.*;

final class Bridge implements Worker.State<Void> {
    final Port port;
    static Bridge local(Path nativeHost) { return new Bridge(obj("local_codec", true), nativeHost); }
    static Bridge query(ClientConfig client, Credential credential, UnifiedQuery.Connection connection, UnifiedQuery.Tables tables) {
        return new Bridge(obj("url", client.endpoint().toString(), "seed_file", credential.seedFile().toString(), "timeout_ms", client.timeoutMillis(),
            "query_client", obj("connection", connection.wire(credential), "timeout_ms", client.timeoutMillis(), "tables", tables == null ? null : tables.wire(credential,connection))), client.nativeHost());
    }
    static Bridge retained(ClientConfig client, Credential credential, Catalog.Connection connection, java.net.URI endpoint) {
        ClientConfig result = new ClientConfig(endpoint, client.profile(), client.timeoutMillis(), client.nativeHost());
        return new Bridge(obj("url", client.endpoint().toString(), "seed_file", credential.seedFile().toString(),
            "query_client", obj("timeout_ms", client.timeoutMillis(), "retained", obj("connection", connection.wire(credential),
            "url", result.endpoint().toString()))), client.nativeHost());
    }
    static Bridge catalog(ClientConfig client, Credential credential, Catalog.Connection connection, String serviceUrl) {
        return new Bridge(obj("url", client.endpoint().toString(), "seed_file", credential.seedFile().toString(), "timeout_ms", client.timeoutMillis(),
            "catalog_client", obj("definition", Catalog.DEFINITION, "connection", connection.wire(credential), "timeout_ms", client.timeoutMillis(), "service_url", serviceUrl)), client.nativeHost());
    }
    private Bridge(JsonObject config, Path nativeHost) {
        if (!"0.0.1".equals(Client.class.getPackage().getImplementationVersion())) throw incompatible("client-sdk-version");
        JsonObject schemas = resource("/io/transit/sdk/client/schemas.json");
        resource("/io/transit/sdk/station/schemas.json").entrySet().forEach(entry -> schemas.add(entry.getKey(), entry.getValue()));
        JsonObject limits = resource("/io/transit/sdk/station/contract.json").getAsJsonObject("limits");
        port = config.has("catalog_client")
            ? new Port("station", nativeHost, config, schemas, "HostRequest", limits.get("catalog_line_bytes").getAsInt(), 96)
            : new Port("station", nativeHost, config, schemas, "HostRequest",
                Math.toIntExact(number(io.transit.client.internal.Values.CONTRACT.getAsJsonObject("limits").get("host_line_bytes"), 1)), 96);
        try {
            JsonObject hello = object(port.request(obj("hello", obj("definition", Catalog.DEFINITION)),
                "station-hello", false, "HostIdentity"));
            if (!hello.equals(obj("host_version", 1, "station_version", 1, "transit_version", 1,
                                  "definition", Catalog.DEFINITION))) throw incompatible("station-definition");
        } catch (RuntimeException | Error error) { port.close(); throw error; }
    }
    JsonObject httpCodec(JsonObject action) {
        return object(port.request(obj("http_codec", action), "http-codec", false, "HttpCodecResult"));
    }
    JsonObject grpcCodec(JsonObject action) {
        return object(port.request(obj("grpc_codec", action), "grpc-codec", false, "GrpcCodecResult"));
    }
    JsonObject documentCodec(JsonObject action) {
        return object(port.request(obj("document_codec", action), "document-codec", false, "DocumentCodecResult"));
    }
    JsonObject unifiedCodec(JsonObject action) {
        return object(port.request(obj("unified_query_codec", action), "unified-query-codec", false, "UnifiedQueryCodecResult"));
    }
    JsonObject unifiedQuery(JsonObject action, boolean mutation) {
        return object(port.request(obj("unified_query", action), "unified-query", mutation, "UnifiedQueryResult"));
    }
    JsonObject catalog(JsonObject action) {
        boolean mutation = action.has("stage") || action.has("admit") ||
            (action.has("operation") && !string(action.getAsJsonObject("operation").get("command")).equals("inspect")) ||
            (action.has("retention") && (action.getAsJsonObject("retention").has("acquire") || action.getAsJsonObject("retention").has("release")));
        return object(port.request(obj("catalog", action), "catalog", mutation, "CatalogResult"));
    }
    @Override public Void evidence() { return null; }
    @Override public void close() { port.close(); }
}
