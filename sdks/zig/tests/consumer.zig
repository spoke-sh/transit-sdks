const std = @import("std");
const client = @import("transit_client");
const protocol = @import("transit_protocol");
const station = @import("transit_station");
const query = @import("transit_query");

test "consumer composes shared client, framework and query types" {
    try std.testing.expect(client == station.client);
    try std.testing.expect(protocol == client.protocol);
    try std.testing.expect(station == query.station);
    try std.testing.expect(@import("transit_fuze") == query.fuze);
    const direct = @import("transit_query_direct");
    try std.testing.expect(direct == query.direct);
    try std.testing.expect(direct.RelationalBridge == query.RelationalBridge);
    try std.testing.expect(direct.TableChangeReader == query.TableChangeReader);
    try std.testing.expect(direct.fuze.QueryValues.Plan == query.Values.Plan);
    try std.testing.expect(direct.fuze.QueryValues.Column == query.Values.Column);
    try std.testing.expect(direct.fuze.QueryValues.Cell == query.Values.Cell);
    try std.testing.expect(@import("transit_catalog") == query.catalog);
    try std.testing.expect(@import("transit_station_document") == query.document);
    _ = @import("transit_station_http");
    _ = @import("transit_station_grpc");
    _ = @import("transit_station_app");
    const sql = @import("transit_sql_client");
    try std.testing.expect(protocol == sql.results.protocol);
    _ = sql.Client.attachTransaction;
    _ = @import("transit_catalog").DirectTransactionClient;
    const data = @import("transit_data_client");
    try std.testing.expect(data.catalog == @import("transit_catalog"));
    _ = data.Catalog;
    _ = data.Context.callDocumentTreeWithAdmission;
    _ = data.Context.callDocumentWithAdmission;
    _ = data.DocumentRecovery.observe;
}

test "Zig consumer saves a Document original with exact principal and partition" {
    const data = @import("transit_data_client");
    const catalog = @import("transit_catalog");
    const scope: protocol.DataLifecycle.Scope = .{ .realm = 1, .resource = 2, .catalog = 3 };
    const request: catalog.DirectDocumentClient.Saved = .{ .definition = protocol.Growth.current_definition, .connection = .{ .scope = scope, .branch = 1, .audience = 8, .principal = 7, .role = null }, .work = .{ .collection_read = .{ .operation = .{ .scope = scope, .principal = 7, .operation = 9 }, .target = .{ .definition = protocol.Growth.current_definition, .interpretation = .{ .object = .{ .scope = scope, .branch = 1, .object = 5 }, .revision = 1, .digest = @splat(6) }, .partition = 2 }, .max_steps = 16, .max_bytes = 512, .page_heads = 1, .page_bytes = 512 } }, .payload = null };
    const saved = try request.save(std.testing.allocator);
    defer std.testing.allocator.free(saved);
    const decoded = try catalog.DirectDocumentClient.Saved.load(std.testing.allocator, saved);
    defer decoded.deinit();
    try std.testing.expectEqualDeep(request, decoded.value);
    try std.testing.expectEqualDeep(try data.DocumentRecovery.key(request.work.identity()), try data.DocumentRecovery.key(decoded.value.work.identity()));
    var foreign = request;
    foreign.connection.principal += 1;
    try std.testing.expectError(error.CatalogDenied, foreign.save(std.testing.allocator));
}
