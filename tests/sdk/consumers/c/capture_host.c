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
static transit_sdk_bytes text_bytes(const char *s) {
    return (transit_sdk_bytes){(const uint8_t *)s, strlen(s)};
}
static void assert_same(transit_sdk_bytes left, transit_sdk_bytes right) {
    assert(left.size == right.size && (!left.size || !memcmp(left.data, right.data, left.size)));
}
static transit_station_capture_request *prepare_grpc_request(
    transit_station_catalog_client *client, transit_station_capture *capture, transit_sdk_resource resource,
    uint64_t namespace_id, uint64_t revision, uint64_t deadline, transit_sdk_bytes route,
    transit_sdk_bytes canonical, transit_capture_digest trust) {
    transit_sdk_bytes method = read_file("c-method"), batch = read_file("batch");
    transit_capture_digest descriptor = digest_file("c-descriptor"), bad = {{0}};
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
    transit_station_capture_request *request = NULL;
    transit_capture_receipt receipt;
    checked(transit_station_capture_grpc(capture, route, &bad, prepared, &request));
    rejected(transit_station_capture_prepare_member(client, request, 0, &receipt));
    transit_station_capture_request_destroy(request);
    checked(transit_station_capture_grpc(capture, route, &trust, prepared, &request));
    transit_station_grpc_request_destroy(prepared);
    free((void *)method.data);
    free((void *)batch.data);
    return request;
}
static transit_station_capture_request *prepare_http_request(
    transit_station_catalog_client *client, transit_station_capture *capture, transit_sdk_resource resource,
    uint64_t namespace_id, uint64_t revision, uint64_t deadline, transit_sdk_bytes route,
    transit_sdk_bytes canonical, transit_capture_digest trust) {
    transit_sdk_bytes body = read_file("c-body");
    transit_station_http_piece target = {.kind=TRANSIT_HTTP_LITERAL, .value=text_bytes("/committed")};
    transit_station_http_piece pieces[] = {{.kind=TRANSIT_HTTP_LITERAL, .value=text_bytes("Bearer ")},
                                           {.kind=TRANSIT_HTTP_SECRET, .name=text_bytes("peer"), .version=1}};
    transit_station_http_header header = {"Authorization", pieces, 2};
    transit_station_http_template call = {TRANSIT_HTTP_POST, &target, 1, &header, 1};
    transit_station_http_options options = {resource, namespace_id, revision, deadline, 1};
    transit_station_http_request *prepared = NULL;
    checked(transit_station_http_prepare(&call, body, &options, NULL, &prepared));
    transit_station_http_request_view view;
    checked(transit_station_http_request_inspect(prepared, &view));
    assert_same(view.metadata, canonical);
    assert_same(view.body, body);
    transit_capture_digest bad = {{0}};
    transit_capture_receipt receipt;
    transit_station_capture_request *request = NULL;
    checked(transit_station_capture_http(capture, route, &bad, prepared, &request));
    rejected(transit_station_capture_prepare_member(client, request, 0, &receipt));
    transit_station_capture_request_destroy(request);
    checked(transit_station_capture_http(capture, route, &trust, prepared, &request));
    transit_station_http_request_destroy(prepared);
    free((void *)body.data);
    return request;
}
static void prepare(transit_station_catalog_client *client, transit_station_capture *capture,
                    transit_sdk_resource resource, uint64_t namespace_id, uint64_t revision, uint64_t deadline,
                    transit_capture_protocol protocol) {
    transit_sdk_bytes route = read_file("c-route"), canonical = read_file("metadata");
    transit_capture_digest trust = digest_file("c-trust");
    checked(transit_station_capture_create(client, capture));
    transit_station_capture_request *request = (protocol == TRANSIT_CAPTURE_HTTP ? prepare_http_request : prepare_grpc_request)(
        client, capture, resource, namespace_id, revision, deadline, route, canonical, trust);
    transit_capture_receipt receipt, again;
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
    free((void *)route.data);
    free((void *)canonical.data);
}
typedef struct context {
    bool preparing;
    transit_capture_protocol protocol;
    transit_station_capture *capture;
    unsigned status;
} context;
static transit_sdk_error handle(void *p, transit_station_turn *turn, const transit_station_input *input) {
    (void)input;
    context *ctx = p;
    if (ctx->preparing) {
        if (ctx->protocol == TRANSIT_CAPTURE_HTTP) {
            uint8_t value[1024];
            memset(value, 255, sizeof(value));
            const char *keys[] = {"one", "two", "three", "four", "five"};
            for (size_t i = 0; i < 5; ++i)
                checked(transit_station_turn_put(turn, text_bytes(keys[i]), (transit_sdk_bytes){value, sizeof(value)}));
        }
        checked(transit_station_turn_freeze_request(turn, ctx->capture));
        return transit_station_turn_journal(turn, (transit_sdk_bytes){(const uint8_t *)"capture request", 15});
    }
    transit_capture_outcome outcome;
    checked(transit_station_turn_complete_caller(turn, ctx->capture, &outcome));
    transit_capture_digest chain = digest_file("c-chain");
    assert(outcome.disposition == TRANSIT_CAPTURE_OBSERVED && outcome.effect && outcome.attempt &&
           outcome.coverage.members && outcome.has_terminal && !memcmp(chain.bytes, outcome.coverage.chain.bytes, 32) &&
           outcome.terminal_code == ctx->status + (ctx->protocol == TRANSIT_CAPTURE_GRPC));
    if (ctx->protocol == TRANSIT_CAPTURE_HTTP)
        return transit_station_turn_put(turn, text_bytes("http-result"), text_bytes("observed"));
    return (transit_sdk_error){0};
}
static void replay(transit_station_catalog_client *client, transit_station_capture *capture, unsigned status, transit_capture_protocol protocol) {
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
        assert(!part.complete && part.ordinal == i && part.protocol == protocol);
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
    assert(next == count && heads == (protocol == TRANSIT_CAPTURE_GRPC ? count : 0) && terminal.complete && terminal.status == status &&
           terminal.coverage.members == coverage.members && !memcmp(terminal.coverage.chain.bytes, chain.bytes, 32));
    transit_replay_item after = {0};
    assert(transit_station_replay_read(reader, &after).kind == TRANSIT_SDK_CLOSED && !after.complete);
    checked(transit_station_replay_close(reader));
    transit_station_replay_destroy(reader);
    free((void *)expected.data);
}
typedef struct {
    transit_station_capture *targets[2];
    transit_capture_preparation_failure originals[2];
} refusals;

static transit_sdk_error settle_refusals(void *opaque, transit_station_turn *turn, const transit_station_input *input) {
    (void)input;
    refusals *saved = opaque;
    for (int i = 0; i < 2; ++i) {
        transit_capture_preparation_failure actual;
        checked(transit_station_turn_complete_preparation(turn, saved->targets[i], &actual));
        assert(!memcmp(actual.proposal.bytes, saved->originals[i].proposal.bytes, 32));
        assert(!strcmp(actual.diagnostic.json, saved->originals[i].diagnostic.json));
    }
    return transit_station_turn_put(turn, text_bytes("handled"), text_bytes("not_dispatched"));
}
static void preparation(transit_station_catalog_client *client, transit_station_binding *binding, const char *phase) {
    refusals saved = {0};
    for (int i = 0; i < 2; ++i) {
        transit_sdk_bytes declaration = read_file(i ? "grpc.capture" : "http.capture");
        checked(transit_station_capture_restore(declaration, &saved.targets[i]));
        free((void *)declaration.data);
        bool found;
        if (!strcmp(phase, "refuse")) {
            checked(transit_station_capture_create(client, saved.targets[i]));
            checked(transit_station_capture_preparation_failure(client, saved.targets[i], &found, &saved.originals[i]));
            assert(!found);
            transit_sdk_bytes bytes = read_file(i ? "grpc.member" : "http.member");
            transit_station_capture_request *request = NULL;
            checked(transit_station_capture_request_restore(bytes, &request));
            free((void *)bytes.data);
            for (unsigned repeat = 0; repeat < 2; ++repeat) {
                transit_capture_receipt receipt;
                transit_sdk_error refusal = transit_station_capture_prepare_member(client, request, 0, &receipt);
                assert(refusal.kind == TRANSIT_SDK_REJECTED && !strcmp(refusal.code,"exchange.preparation_failed"));
                assert(!refusal.diagnostic_invalid && refusal.diagnostic.size);
            }
            transit_station_capture_request_destroy(request);
        }
        checked(transit_station_capture_preparation_failure(client, saved.targets[i], &found, &saved.originals[i]));
        assert(found && strstr(saved.originals[i].diagnostic.json, i ? "InvalidGrpcBatch" : "InvalidHttpRequest"));
    }
    if (!strcmp(phase,"complete")) {
        transit_station_behavior *session = NULL;
        checked(transit_station_behavior_bind(client,binding,&session));
        transit_station_step_result step = TRANSIT_STATION_RECOVERING;
        for (int i=0;i<16 && step==TRANSIT_STATION_RECOVERING;i++)
            checked(transit_station_behavior_step(session,TRANSIT_STATION_BLOCK_INPUT,settle_refusals,&saved,&step));
        assert(step==TRANSIT_STATION_COMMITTED);
        transit_station_behavior_destroy(session);
    }
    for (int i=0;i<2;++i) transit_station_capture_destroy(saved.targets[i]);
}
int main(int argc, char **argv) {
    assert(argc == 8 || argc == 4);
    const char *phase = argv[1];
    base = argv[3];
    transit_sdk_bytes original = read_file("binding");
    transit_station_binding *binding = NULL;
    checked(transit_station_binding_restore(original, &binding));
    free((void *)original.data);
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
    if (argc == 4) {
        preparation(client, binding, phase);
        transit_station_binding_destroy(binding);
        transit_station_catalog_client_destroy(client);
        return 0;
    }
    transit_sdk_bytes type = read_file("c-protocol");
    assert(!strcmp((const char *)type.data,"http") || !strcmp((const char *)type.data,"grpc"));
    transit_capture_protocol protocol = !strcmp((const char *)type.data,"http") ? TRANSIT_CAPTURE_HTTP : TRANSIT_CAPTURE_GRPC;
    free((void *)type.data);
    transit_sdk_bytes saved = read_file("c-declaration"), code = read_file("status");
    transit_station_capture *capture = NULL;
    checked(transit_station_capture_restore(saved, &capture));
    free((void *)saved.data);
    unsigned status = (unsigned)strtoul((const char *)code.data, NULL, 10);
    free((void *)code.data);
    if (!strcmp(phase, "attempts")) {
        checked(transit_station_capture_create(client, capture));
        checked(transit_station_capture_attempts(client, capture, 2));
    } else if (!strcmp(phase, "followup")) {
        transit_station_capture_request *parent = NULL, *child = NULL;
        transit_sdk_bytes before = read_file("c-parent-request"), after = read_file("c-child-request");
        checked(transit_station_capture_request_restore(before, &parent));
        checked(transit_station_capture_request_restore(after, &child));
        free((void *)before.data);
        free((void *)after.data);
        for (unsigned int i = 0; i < 2; ++i) {
            transit_capture_lineage lineage;
            transit_sdk_buffer root_input = {0};
            checked(transit_station_capture_followup(client, parent, TRANSIT_CAPTURE_RETRY, child, &lineage, &root_input));
            assert(lineage.root == lineage.parent && lineage.child != lineage.root && lineage.ordinal == 2);
            assert(lineage.policy == 11 && lineage.reason == TRANSIT_CAPTURE_RETRY && root_input.size > 0);
            transit_sdk_buffer_release(&root_input);
        }
        transit_station_capture_request_destroy(child);
        transit_station_capture_request_destroy(parent);
    } else if (reading)
        replay(client, capture, status, protocol);
    else {
        context ctx = {!strcmp(phase, "prepare"), protocol, capture, status};
        assert(ctx.preparing || !strcmp(phase, "complete"));
        if (ctx.preparing)
            prepare(client, capture, connection.scope.resource, strtoull(argv[4], NULL, 10),
                    strtoull(argv[5], NULL, 10), strtoull(argv[6], NULL, 10), protocol);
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
