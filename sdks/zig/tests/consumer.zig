const std = @import("std");
const client = @import("transit_client");
const protocol = @import("transit_protocol");
const station = @import("transit_station");
const query = @import("transit_query");

test "consumer composes shared client, framework and query types" {
    try std.testing.expect(@import("transit_data_client") == station.data);
    try std.testing.expect(protocol == client.protocol);
    try std.testing.expect(protocol == station.protocol);
    try std.testing.expect(protocol == query.protocol);
    try std.testing.expect(@import("transit_fuze") == query.fuze);
    const direct = @import("transit_query_direct");
    try std.testing.expect(direct == query.direct);
    try std.testing.expect(direct.RelationalBridge == query.RelationalBridge);
    try std.testing.expect(direct.TableChangeReader == query.TableChangeReader);
    try std.testing.expect(direct.fuze.QueryValues.Plan == query.Values.Plan);
    try std.testing.expect(direct.fuze.QueryValues.Column == query.Values.Column);
    try std.testing.expect(direct.fuze.QueryValues.Cell == query.Values.Cell);
    try std.testing.expect(@import("transit_catalog") == query.catalog);
    const capture = @import("transit_exchange_capture");
    const http = @import("transit_http_exchange");
    const grpc = @import("transit_grpc_exchange");
    try std.testing.expect(capture == http.Capture and capture == grpc.Capture);
    try std.testing.expect(capture.catalog == station.catalog);
    try std.testing.expect(http.http == @import("transit_station_http"));
    try std.testing.expect(grpc.rpc == @import("transit_station_grpc"));
    _ = http.Transcript.next;
    _ = grpc.Transcript.next;
    _ = @import("transit_flight_exchange").next;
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

test "Zig consumer prepares a causal Document payload for a saved direct mutation" {
    const logical = @import("transit_document").LogicalChange;
    const catalog = @import("transit_catalog");
    const scope: protocol.DataLifecycle.Scope = .{ .realm = 1, .resource = 2, .catalog = 3 };
    const header: logical.Header = .{ .definition = protocol.Growth.definition_bytes, .document = @splat(0x22), .replica = @splat(0xe3), .epoch = 1, .sequence = 1, .preceding_sequence = 0, .operations = 1 };
    var buffer: [256]u8 = undefined;
    const bytes = try logical.encode(header, &.{.{ .field = "name", .value = .{ .kind = .string, .bytes = "train" } }}, &buffer);
    var arena = std.heap.ArenaAllocator.init(std.testing.allocator);
    defer arena.deinit();
    const request: catalog.DirectDocumentClient.Saved = .{
        .definition = protocol.Growth.current_definition,
        .connection = .{ .scope = scope, .branch = 1, .audience = 8, .principal = 7, .role = null },
        .work = .{ .mutation = .{
            .target = .{ .partition = .{ .definition = protocol.Growth.current_definition, .interpretation = .{ .object = .{ .scope = scope, .branch = 1, .object = 5 }, .revision = 1, .digest = @splat(6) }, .partition = 0 }, .document = header.document },
            .operation = .{ .scope = scope, .principal = 7, .operation = 11 },
            .lineage = .{ .profile = .causal_crdt, .merge_epoch = 1, .base_revision = 0, .parent_revision = null, .raw_span = null, .replica = .{ .id = header.replica, .epoch = 1, .sequence = 1, .preceding_sequence = 0 } },
            .operations = 1,
            .payload = catalog.storage.LogBatch.content(bytes),
        } },
        .payload = try catalog.DirectTableProtocol.Binary.encode(arena.allocator(), bytes),
    };
    const saved = try request.save(arena.allocator());
    const restored = try catalog.DirectDocumentClient.Saved.load(std.testing.allocator, saved);
    defer restored.deinit();
    try std.testing.expectEqualDeep(request, restored.value);
}
