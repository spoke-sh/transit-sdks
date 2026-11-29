using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text.Json.Nodes;
using Transit.Client;
using Transit.Client.Internal;
using RawBridge = Transit.Client.Internal.Bridge;

namespace Transit.Station.Sdk.Internal;

internal sealed class Bridge : IWorkerState<object?>
{
    private static readonly JsonObject Schemas = Value.Object(Value.ReadContract(typeof(Bridge).Assembly, "transit.station.contract.json")["schemas"]);
    private readonly NativePackage package;
    internal readonly NativeApi Api;
    private IntPtr queryClient;
    private IntPtr catalogClient;
    internal Bridge(string? nativeDirectory)
    {
        if (typeof(Transit.Client.Client).Assembly.GetCustomAttribute<AssemblyInformationalVersionAttribute>()?.InformationalVersion != "0.0.1") throw Value.Incompatible("client-sdk-version");
        package = new NativePackage("station", nativeDirectory);
        try {
            Api = new NativeApi(package.Library);
            if (Api.station_abi_definition_matches(Value.Utf8.GetBytes(NativeApi.Definition), (nuint)NativeApi.Definition.Length) != 1 || Api.station_abi_version() != NativeApi.Version) throw Value.Incompatible("station-version");
        } catch (Exception error) {
            package.Dispose();
            if (error is EntryPointNotFoundException or MarshalDirectiveException) throw Value.Incompatible("native-exports");
            throw;
        }
    }
    internal static Bridge OpenQuery(ClientConfig config, Credential identity, UnifiedQuery.Connection connection, UnifiedQuery.Tables? tables)
    {
        var value = Value.Obj(("connection", connection.Wire(identity)), ("timeout_ms", config.TimeoutMillis), ("tables", tables?.Wire(identity, connection)));
        var bridge = ConfiguredQuery(config, identity, value);
        try {
            var caps = Value.Object(bridge.UnifiedQuery(Value.Obj(("capabilities", Value.Obj())))["capabilities"]);
            if (Value.Number(caps["version"], 1) != 1) throw Value.Incompatible("query-version");
            foreach (string kind in new[] { "kv", "table", "document" }) if (!Value.Boolean(caps[kind])) throw Value.Incompatible("query-source");
            return bridge;
        } catch (Exception) { bridge.Dispose(); throw; }
    }
    internal static Bridge OpenRetained(ClientConfig config, Credential identity, Catalog.Connection connection, Uri resultUrl)
    {
        var result = new ClientConfig(resultUrl, config.Profile, config.TimeoutMillis, config.NativeDirectory);
        return ConfiguredQuery(config, identity, Value.Obj(("timeout_ms",config.TimeoutMillis),
            ("retained",Value.Obj(("connection",connection.Wire(identity)),("url",result.NativeEndpoint)))));
    }
    private static Bridge ConfiguredQuery(ClientConfig config, Credential identity, JsonObject value)
    {
        Bridge bridge = new(config.NativeDirectory);
        try {
            byte[] endpoint = Value.Utf8.GetBytes(config.NativeEndpoint);
            byte[] document = Value.Json(value);
            byte[] seed = RawBridge.Seed(identity.SeedFile);
            try {
                uint status = bridge.Api.station_unified_query_create(NativeApi.Version, endpoint, (nuint)endpoint.Length, seed, document, (nuint)document.Length, out bridge.queryClient);
                if (status != 0) throw Value.NativeError(status, null, "query-create");
                if (bridge.queryClient == IntPtr.Zero) throw Value.Incompatible("query-create");
            } finally { CryptographicOperations.ZeroMemory(seed); }
            return bridge;
        } catch (Exception) { bridge.Dispose(); throw; }
    }
    internal JsonObject UnifiedCodec(JsonObject action)
    {
        Schema.Require(Value.Object(Schemas["UnifiedQueryCodecAction"]), action);
        byte[] bytes = Value.Json(action);
        if (bytes.Length > Value.MaxBody) throw new ArgumentException("Query codec action exceeds its bound");
        uint status = Api.station_unified_query_codec(bytes, (nuint)bytes.Length, out var buffer);
        return Result(status, buffer, "query-codec", schema: "UnifiedQueryCodecResult");
    }
    internal static Bridge OpenCatalog(ClientConfig config, Credential identity, Catalog.Connection connection, string? serviceUrl)
    {
        Bridge bridge = new(config.NativeDirectory);
        try {
            byte[] endpoint = Value.Utf8.GetBytes(config.NativeEndpoint);
            byte[] document = Value.Json(Value.Obj(("definition", Sdk.Catalog.ContractDefinition), ("connection", connection.Wire(identity)), ("timeout_ms", config.TimeoutMillis), ("service_url", serviceUrl)));
            byte[] seed = RawBridge.Seed(identity.SeedFile);
            try {
                uint status = bridge.Api.station_catalog_create(NativeApi.Version, endpoint, (nuint)endpoint.Length, seed, document, (nuint)document.Length, out bridge.catalogClient);
                if (status != 0) throw Value.NativeError(status, null, "catalog-create");
                if (bridge.catalogClient == IntPtr.Zero) throw Value.Incompatible("catalog-create");
            } finally { CryptographicOperations.ZeroMemory(seed); }
            Sdk.Catalog.ParseCapabilities(Value.Object(bridge.Catalog(Value.Obj(("catalog", Value.Obj(("capabilities", Value.Obj())))))["catalog"])["capabilities"]);
            return bridge;
        } catch (Exception) { bridge.Dispose(); throw; }
    }
    internal JsonObject Catalog(JsonObject action) => Catalog(Sdk.Catalog.ActionBytes(action));
    internal JsonObject Catalog(byte[] bytes)
    {
        if (bytes.Length > Sdk.Catalog.Limit("catalog_action_bytes")) throw new ArgumentException("Catalog action exceeds its bound");
        var action = Value.Object(Value.Parse(bytes, 96));
        Schema.Require(Value.Object(Schemas["CatalogAction"]), action);
        uint status = Api.station_catalog_call(catalogClient, bytes, (nuint)bytes.Length, out var buffer);
        bool mutation = action.ContainsKey("stage") || action.ContainsKey("admit") ||
            (action["operation"] is JsonObject operation && Value.String(operation["command"]) != "inspect") ||
            (action["retention"] is JsonObject retention && (retention.ContainsKey("acquire") || retention.ContainsKey("release")));
        return Result(status, buffer, "catalog", mutation && (status is 0 or 6), "CatalogResult", Sdk.Catalog.Limit("catalog_action_bytes"), 96);
    }
    internal static void Validate(string schema, JsonNode action) => Schema.Require(Value.Object(Schemas[schema]), action);
    internal enum StationFamily { Behavior, Capture, Replay }
    internal JsonObject StationCall(JsonObject action, StationFamily surface, bool mutation)
    {
        string family = surface.ToString();
        Validate(family + "Action", action);
        byte[] bytes = Value.Utf8.GetBytes(action.ToJsonString(Sdk.Catalog.CatalogJson));
        int bound = Sdk.Catalog.Limit("handler_action_bytes");
        if (bytes.Length > bound) throw new ArgumentException("Station action exceeds its bound");
        IntPtr buffer;
        uint status = surface switch {
            StationFamily.Behavior => Api.station_behavior_call(catalogClient, bytes, (nuint)bytes.Length, out buffer),
            StationFamily.Replay => Api.station_replay_call(catalogClient, bytes, (nuint)bytes.Length, out buffer),
            StationFamily.Capture => Api.station_capture_call(catalogClient, bytes, (nuint)bytes.Length, out buffer),
            _ => throw new ArgumentOutOfRangeException(nameof(surface))
        };
        return Result(status, buffer, family, mutation && (status is 0 or 6), family + "Result", bound, 96);
    }
    internal JsonObject UnifiedQuery(JsonObject action, bool mutation = false)
    {
        Schema.Require(Value.Object(Schemas["UnifiedQueryAction"]), action);
        byte[] bytes = Value.Json(action);
        if (bytes.Length > Value.MaxBody) throw new ArgumentException("Query action exceeds its bound");
        uint status = Api.station_unified_query_call(queryClient, bytes, (nuint)bytes.Length, out var buffer);
        return Result(status, buffer, "query", mutation && status == 0, "UnifiedQueryResult");
    }
    internal JsonObject HttpCodec(JsonObject action)
    {
        byte[] bytes = Value.Json(action);
        if (bytes.Length > Value.MaxBody) throw new ArgumentException("HTTP action exceeds its bound");
        uint status = Api.station_http_codec(bytes, (nuint)bytes.Length, out var buffer);
        return Result(status, buffer, "http-codec", schema: "HttpCodecResult");
    }
    internal JsonObject GrpcCodec(JsonObject action)
    {
        byte[] bytes = Value.Json(action);
        if (bytes.Length > Value.MaxBody) throw new ArgumentException("RPC action exceeds its bound");
        uint status = Api.station_grpc_codec(bytes, (nuint)bytes.Length, out var buffer);
        return Result(status, buffer, "grpc-codec", schema: "GrpcCodecResult");
    }
    internal JsonObject DocumentCodec(JsonObject action)
    {
        byte[] bytes = Value.Json(action);
        if (bytes.Length > Sdk.Catalog.Limit("handler_action_bytes")) throw new ArgumentException("Document codec action exceeds its bound");
        Validate("DocumentCodecAction", action);
        uint status = Api.station_document_codec(bytes, (nuint)bytes.Length, out var buffer);
        return Result(status, buffer, "document-codec", schema: "DocumentCodecResult");
    }
    internal byte[] Buffer(uint status, IntPtr pointer, string phase, int? maximum = null)
    {
        byte[] bytes;
        try {
            nuint size = pointer == IntPtr.Zero ? 0 : Api.station_buffer_size(pointer);
            if (size > (nuint)(maximum ?? Value.MaxLine)) throw Value.Incompatible("native-buffer-bound");
            bytes = new byte[(int)size];
            if (size > 0) Marshal.Copy(Api.station_buffer_data(pointer), bytes, 0, bytes.Length);
        } finally { Api.station_buffer_destroy(pointer); }
        if (status != 0) {
            JsonNode? detail = null;
            if (bytes.Length != 0) { try { detail = Value.Parse(bytes); } catch (TransitException) { } }
            throw Value.NativeError(status, detail, phase, payload => Api.station_diagnostic_validate(payload, (nuint)payload.Length) == 1);
        }
        return bytes;
    }
    private JsonObject Result(uint status, IntPtr pointer, string phase, bool mutation = false, string? schema = null, int? maximum = null, int maxDepth = 64)
    {
        try {
            JsonObject value = Value.Object(Value.Parse(Buffer(status, pointer, phase, maximum), maxDepth));
            if (schema is not null) Schema.Require(Value.Object(Schemas[schema]), value);
            return value;
        }
        catch (TransitException error) when (mutation && !error.Rejected && error.Kind != ErrorKind.UnknownOutcome) {
            throw new TransitException(ErrorKind.UnknownOutcome, "receipt", 6);
        } catch (Exception error) when (mutation && error is not TransitException) { throw new TransitException(ErrorKind.UnknownOutcome, "receipt", 6); }
    }
    public object? Evidence() => null;
    public void Dispose()
    {
        if (catalogClient != IntPtr.Zero) { Api.station_catalog_destroy(catalogClient); catalogClient = IntPtr.Zero; }
        if (queryClient != IntPtr.Zero) { Api.station_unified_query_destroy(queryClient); queryClient = IntPtr.Zero; }
        package.Dispose();
    }
}
