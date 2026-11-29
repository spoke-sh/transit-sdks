#define _POSIX_C_SOURCE 200809L
#include <transit/capture.h>
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>

static const char *base;
static char path[4096];
static const char *fixture(const char *suffix) {
    int n = snprintf(path, sizeof(path), "%s.%s", base, suffix);
    assert(n > 0 && (size_t)n < sizeof(path));
    return path;
}
static void checked(transit_sdk_error result) {
    if (result.kind != TRANSIT_SDK_OK) {
        fprintf(stderr, "C capture failed in %s (%s, SDK %d, native %u)\n", result.phase, result.code, (int)result.kind,
                result.native_status);
        abort();
    }
}
static void rejected(transit_sdk_error e) { assert(e.kind != TRANSIT_SDK_OK && e.kind != TRANSIT_SDK_UNKNOWN_OUTCOME); }
static transit_sdk_bytes read_file(const char *suffix) {
    FILE *f = fopen(fixture(suffix), "rb");
    assert(f);
    assert(!fseek(f, 0, SEEK_END));
    long n = ftell(f);
    assert(n >= 0 && n <= 1000000);
    rewind(f);
    uint8_t *data = calloc((size_t)n + 1, 1);
    assert(data);
    assert(fread(data, 1, (size_t)n, f) == (size_t)n);
    fclose(f);
    return (transit_sdk_bytes){data, (size_t)n};
}
static uint32_t u32le(const uint8_t *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
static size_t messages(transit_sdk_bytes framed, transit_sdk_bytes *out, size_t capacity) {
    size_t count = 0;
    while (framed.size) {
        assert(framed.size >= 4 && count < capacity);
        uint32_t n = u32le(framed.data);
        assert(n <= framed.size - 4);
        out[count++] = (transit_sdk_bytes){framed.data + 4, n};
        framed.data += 4 + n;
        framed.size -= 4 + n;
    }
    return count;
}
static transit_capture_digest digest_file(const char *name) {
    transit_sdk_bytes data = read_file(name);
    assert(data.size == 32);
    transit_capture_digest d;
    memcpy(d.bytes, data.data, 32);
    free((void *)data.data);
    return d;
}
static void prepare(transit_station_catalog_client *client, transit_station_capture *capture,
                    transit_sdk_resource resource, uint64_t namespace_id, uint64_t revision, uint64_t deadline) {
    transit_sdk_bytes method = read_file("c-method"), route = read_file("c-route"), batch = read_file("batch"),
                      canonical = read_file("metadata");
    transit_capture_digest descriptor = digest_file("c-descriptor"), trust = digest_file("c-trust"), bad = {{0}};
    transit_station_grpc_template call = {0};
    assert(method.size < sizeof(call.method.path));
    memcpy(call.method.path, method.data, method.size);
    memcpy(call.method.descriptor_digest, descriptor.bytes, 32);
    call.method.shape = TRANSIT_GRPC_UNARY;
    uint8_t bytes[] = {0, 255, 128};
    transit_station_grpc_metadata headers[] = {
        {.name = "authorization", .secret = true, .binding = "peer", .version = 1},
        {.name = "x-original-bin", .bytes = {bytes, sizeof(bytes)}}};
    call.metadata = headers;
    call.metadata_count = 2;
    assert(batch.size >= 8 && !memcmp(batch.data, "GRB1", 4));
    transit_sdk_bytes request_messages[64];
    size_t count = messages((transit_sdk_bytes){batch.data + 8, batch.size - 8}, request_messages, 64);
    assert(count == u32le(batch.data + 4));
    transit_station_grpc_options options = {resource, namespace_id, revision, deadline, 1};
    transit_station_grpc_request *prepared = NULL;
    checked(transit_station_grpc_prepare(&call, request_messages, count, &options, NULL, &prepared));
    transit_station_grpc_request_view v;
    checked(transit_station_grpc_request_inspect(prepared, &v));
    assert(v.metadata.size == canonical.size && !memcmp(v.metadata.data, canonical.data, canonical.size) &&
           v.batch.size == batch.size && !memcmp(v.batch.data, batch.data, batch.size));
    checked(transit_station_capture_create(client, capture));
    transit_station_capture_request *request = NULL;
    transit_capture_receipt receipt, again;
    checked(transit_station_capture_grpc(capture, route, &bad, prepared, &request));
    rejected(transit_station_capture_prepare_member(client, request, 0, &receipt));
    transit_station_capture_request_destroy(request);
    checked(transit_station_capture_grpc(capture, route, &trust, prepared, &request));
    transit_station_grpc_request_destroy(prepared);
    transit_sdk_buffer saved;
    checked(transit_station_capture_request_export(request, &saved));
    transit_station_capture_request_destroy(request);
    checked(transit_station_capture_request_restore((transit_sdk_bytes){saved.data, saved.size}, &request));
    transit_sdk_buffer_release(&saved);
    transit_capture_digest declaration = {{0}};
    for (uint32_t i = 0;; ++i) {
        checked(transit_station_capture_prepare_member(client, request, i, &receipt));
        checked(transit_station_capture_prepare_member(client, request, i, &again));
        if (!i)
            declaration = receipt.declaration;
        assert(receipt.ordinal == i && again.ordinal == i && again.last == receipt.last &&
               !memcmp(again.declaration.bytes, declaration.bytes, 32));
        if (receipt.last)
            break;
    }
    transit_station_capture_request_destroy(request);
    free((void *)method.data);
    free((void *)route.data);
    free((void *)batch.data);
    free((void *)canonical.data);
}
typedef struct context {
    bool preparing;
    transit_station_capture *capture;
    unsigned status;
} context;
static transit_sdk_error handle(void *p, transit_station_turn *turn, const transit_station_input *input) {
    (void)input;
    context *ctx = p;
    if (ctx->preparing) {
        checked(transit_station_turn_freeze_request(turn, ctx->capture));
        return transit_station_turn_journal(turn, (transit_sdk_bytes){(const uint8_t *)"capture request", 15});
    }
    transit_capture_outcome outcome;
    checked(transit_station_turn_complete_caller(turn, ctx->capture, &outcome));
    transit_capture_digest chain = digest_file("c-chain");
    assert(outcome.disposition == TRANSIT_CAPTURE_OBSERVED && outcome.effect && outcome.attempt &&
           outcome.coverage.members && outcome.has_terminal && !memcmp(chain.bytes, outcome.coverage.chain.bytes, 32) &&
           outcome.terminal_code == ctx->status + 1);
    return (transit_sdk_error){0};
}
static void replay(transit_station_catalog_client *client, transit_station_capture *capture, unsigned status) {
    transit_capture_digest bad = {{0}}, chain = digest_file("c-chain");
    transit_station_replay *reader = NULL;
    rejected(transit_station_replay_open(client, capture, bad, TRANSIT_CAPTURE_RECORDED, &reader));
    assert(!reader);
    checked(transit_station_replay_open(client, capture, chain, TRANSIT_CAPTURE_RECORDED, &reader));
    transit_capture_coverage coverage;
    checked(transit_station_replay_coverage(reader, &coverage));
    assert(coverage.members && !memcmp(coverage.chain.bytes, chain.bytes, 32));
    transit_sdk_bytes expected = read_file("expected"), parts[64];
    size_t count = messages(expected, parts, 64), next = 0, offset = 0, heads = 0;
    for (uint32_t i = 0; i < coverage.members; ++i) {
        transit_replay_item part;
        checked(transit_station_replay_read(reader, &part));
        assert(!part.complete && part.ordinal == i && part.protocol == TRANSIT_CAPTURE_GRPC);
        if (!strcmp(part.kind, "response_message"))
            ++heads;
        if (!strcmp(part.kind, "response_body")) {
            for (size_t j = 0; j < part.data.size; ++j) {
                while (next < count && offset == parts[next].size) {
                    ++next;
                    offset = 0;
                }
                assert(next < count && part.data.data[j] == parts[next].data[offset++]);
            }
        }
        transit_sdk_buffer_release(&part.data);
    }
    while (next < count && offset == parts[next].size) {
        ++next;
        offset = 0;
    }
    transit_replay_item terminal;
    checked(transit_station_replay_read(reader, &terminal));
    assert(next == count && heads == count && terminal.complete && terminal.status == status &&
           terminal.coverage.members == coverage.members && !memcmp(terminal.coverage.chain.bytes, chain.bytes, 32));
    transit_replay_item after = {0};
    assert(transit_station_replay_read(reader, &after).kind == TRANSIT_SDK_CLOSED && !after.complete);
    checked(transit_station_replay_close(reader));
    transit_station_replay_destroy(reader);
    free((void *)expected.data);
}
int main(int argc, char **argv) {
    assert(argc == 8);
    const char *phase = argv[1];
    base = argv[3];
    transit_sdk_bytes original = read_file("binding"), saved = read_file("c-declaration"), code = read_file("status");
    transit_station_binding *binding = NULL;
    checked(transit_station_binding_restore(original, &binding));
    free((void *)original.data);
    transit_station_capture *capture = NULL;
    checked(transit_station_capture_restore(saved, &capture));
    free((void *)saved.data);
    unsigned status = (unsigned)strtoul((const char *)code.data, NULL, 10);
    free((void *)code.data);
    transit_station_catalog_connection connection;
    uint64_t principal;
    checked(transit_station_binding_connection(binding, &connection, &principal));
    bool reading = !strcmp(phase, "replay");
    if (reading) {
        uint64_t viewer = strtoull(argv[7], NULL, 10);
        assert(viewer != principal);
        principal = viewer;
    }
    transit_sdk_credential credential = {connection.scope.resource.realm, principal,
                                         fixture(reading ? "c-reader-seed" : "seed")};
    transit_sdk_config config = transit_sdk_growing_config(argv[2]);
    config.timeout_ms = 10000;
    transit_station_catalog_client *client = NULL;
    checked(transit_station_catalog_open(&config, &credential, connection, NULL, &client));
    if (reading)
        replay(client, capture, status);
    else {
        context ctx = {!strcmp(phase, "prepare"), capture, status};
        assert(ctx.preparing || !strcmp(phase, "complete"));
        if (ctx.preparing)
            prepare(client, capture, connection.scope.resource, strtoull(argv[4], NULL, 10),
                    strtoull(argv[5], NULL, 10), strtoull(argv[6], NULL, 10));
        transit_station_behavior *session = NULL;
        checked(transit_station_behavior_bind(client, binding, &session));
        transit_station_step_result result = TRANSIT_STATION_RECOVERING;
        for (unsigned i = 0; i < 16 && result == TRANSIT_STATION_RECOVERING; ++i)
            checked(transit_station_behavior_step(session, TRANSIT_STATION_BLOCK_INPUT, handle, &ctx, &result));
        assert(result == TRANSIT_STATION_COMMITTED);
        transit_station_behavior_destroy(session);
    }
    transit_station_binding_destroy(binding);
    transit_station_capture_destroy(capture);
    transit_station_catalog_client_destroy(client);
    return 0;
}
