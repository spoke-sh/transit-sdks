/* Independent C11 host for the installed SDK and the runtime replacement oracle. */
#include <transit/behavior.h>
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static void checked(transit_sdk_error result) {
    if (result.kind != TRANSIT_SDK_OK) {
        fprintf(stderr, "C behavior failed in %s (%s, SDK %d, native %u)\n", result.phase, result.code,
                (int)result.kind, result.native_status);
        abort();
    }
}
static transit_sdk_bytes string_bytes(const char *s) { return (transit_sdk_bytes){(const uint8_t *)s, strlen(s)}; }

typedef struct context {
    const char *schedule, *table_name;
    transit_station_turn *retained;
    uint64_t claim_turn;
    unsigned calls;
} context;
static void *detached(void *pointer) {
    transit_sdk_error result = transit_station_turn_put(pointer, string_bytes("late"), string_bytes("invalid"));
    assert(result.kind == TRANSIT_SDK_BUSY);
    return NULL;
}
static void documents(transit_station_turn *turn) {
    for (unsigned byte = 13; byte <= 14; ++byte) {
        transit_document_basis basis = {.merge_epoch = 1, .byte_limit = 65536};
        memset(basis.document.bytes, (int)byte, 16);
        transit_station_document_head *head = NULL;
        checked(transit_station_turn_document_head(turn, basis.document, &head));
        assert(!head);
        transit_document_scalar value = {.kind = TRANSIT_DOC_STRING, .as.bytes = string_bytes("handled")};
        transit_document_edit edit = {.kind = TRANSIT_DOC_FIELD, .value = &value, .as.field = string_bytes("status")};
        transit_document_causal change = {.sequence = 1, .edits = &edit, .edit_count = 1};
        memset(change.replica.bytes, 42, 16);
        checked(transit_station_turn_document_causal(turn, basis, &change));
        checked(transit_station_turn_document_head(turn, basis.document, &head));
        transit_station_document_version version;
        checked(transit_station_document_head_get(head, &version));
        assert(!memcmp(version.document.bytes, basis.document.bytes, 16) && version.revision == 1 && !version.deleted);
        if (byte == 14) {
            checked(transit_station_turn_document_delete(turn, head));
            transit_station_document_head_destroy(head);
            head = NULL;
            checked(transit_station_turn_document_head(turn, basis.document, &head));
            checked(transit_station_document_head_get(head, &version));
            assert(version.deleted && version.deleted_revision == 2);
        }
        transit_station_document_head_destroy(head);
    }
}
static transit_sdk_error handle(void *pointer, transit_station_turn *turn, const transit_station_input *input) {
    context *ctx = pointer;
    assert(ctx->calls++ == 0 && input->kind == TRANSIT_STATION_CAST);
    ctx->claim_turn = input->claim_turn;
    ctx->retained = turn;
    transit_station_turn_retain(turn);
    pthread_t worker;
    assert(!pthread_create(&worker, NULL, detached, turn));
    assert(!pthread_join(worker, NULL));
    bool large = !strcmp(ctx->schedule, "large");
    assert(input->body.size == (large ? 1024u : 128u));
    for (size_t i = 0; i < input->body.size; ++i)
        assert(input->body.data[i] == (large ? 255 : (i * 31 + 7) % 256));
    bool found;
    transit_sdk_buffer value = {0};
    checked(transit_station_turn_get(turn, string_bytes("value"), &found, &value));
    assert(!found);
    const char *keys[] = {"value", "two", "three", "four", "five", "six"};
    for (size_t i = 0; i < (large ? 6u : 1u); ++i)
        checked(transit_station_turn_put(turn, string_bytes(keys[i]), input->body));
    checked(transit_station_turn_get(turn, string_bytes("value"), &found, &value));
    assert(found && value.size == input->body.size && !memcmp(value.data, input->body.data, value.size));
    transit_sdk_buffer_release(&value);
    if (!strcmp(ctx->schedule, "dispatch"))
        _exit(86);

    transit_logical_type_view type = {.kind = TRANSIT_LOGICAL_INT64};
    transit_logical_atom atom = {.kind = TRANSIT_ATOM_SIGNED, .as.signed_value = {42, 0}};
    transit_station_row_cell key = {
        .field = {.name = string_bytes("id"), .type = &type},
        .cell = {.state = TRANSIT_LOGICAL_VALUE, .as.value = {.kind = TRANSIT_VALUE_ATOM, .as.atom = atom}}};
    transit_station_row *row = NULL;
    checked(transit_station_turn_read_table(turn, &key, 1, &row));
    assert(!row);
    char sql[192];
    int n = snprintf(sql, sizeof(sql), "INSERT INTO %s (id) VALUES ($1)", ctx->table_name);
    assert(n > 0 && (size_t)n < sizeof(sql));
    transit_station_parameter parameter = {&type, &atom};
    checked(transit_station_turn_table(turn, sql, &parameter, 1));
    checked(transit_station_turn_read_table(turn, &key, 1, &row));
    assert(row);
    const transit_station_row_cell *cells;
    size_t count;
    checked(transit_station_row_get(row, &cells, &count));
    assert(count == 1 && cells[0].field.type->kind == TRANSIT_LOGICAL_INT64 &&
           cells[0].cell.state == TRANSIT_LOGICAL_VALUE && cells[0].cell.as.value.kind == TRANSIT_VALUE_ATOM &&
           cells[0].cell.as.value.as.atom.as.signed_value.low == 42);
    transit_station_row_destroy(row);
    if (!strcmp(ctx->schedule, "decision") || !strcmp(ctx->schedule, "exception"))
        documents(turn);
    checked(transit_station_turn_journal(turn, string_bytes("handled")));
    checked(transit_station_turn_emit(turn, input->body));
    if (!strcmp(ctx->schedule, "exception") || !strcmp(ctx->schedule, "stop"))
        return (transit_sdk_error){.kind = TRANSIT_SDK_HANDLER_ERROR, .phase = "application"};
    if (!strcmp(ctx->schedule, "poison")) {
        uint8_t oversized[1025] = {0};
        transit_sdk_error error = transit_station_turn_get(turn, (transit_sdk_bytes){oversized, sizeof(oversized)}, &found, &value);
        assert(!strcmp(error.code, "TablePayloadTooLarge") && !found && !value.data);
    }
    return (transit_sdk_error){0};
}
int main(int argc, char **argv) {
    assert(argc == 5);
    FILE *file = fopen(argv[4], "rb");
    assert(file);
    uint8_t saved[65537];
    size_t n = fread(saved, 1, sizeof(saved), file);
    assert(n && n < sizeof(saved) && !ferror(file));
    fclose(file);
    transit_station_binding *binding = NULL;
    checked(transit_station_binding_restore((transit_sdk_bytes){saved, n}, &binding));
    transit_sdk_buffer exported;
    checked(transit_station_binding_export(binding, &exported));
    transit_station_binding_destroy(binding);
    binding = NULL;
    checked(transit_station_binding_restore((transit_sdk_bytes){exported.data, exported.size}, &binding));
    transit_sdk_buffer_release(&exported);
    transit_station_catalog_connection connection;
    uint64_t principal, pid;
    checked(transit_station_binding_connection(binding, &connection, &principal));
    context ctx = {.schedule = argv[1]};
    checked(transit_station_binding_actor(binding, &pid, &ctx.table_name));
    assert(pid);
    transit_sdk_config config = transit_sdk_growing_config(argv[2]);
    config.timeout_ms = 10000;
    transit_sdk_credential credential = {connection.scope.resource.realm, principal, argv[3]};
    transit_station_catalog_client *client = NULL;
    checked(transit_station_catalog_open(&config, &credential, connection, NULL, &client));
    transit_station_behavior *session = NULL;
    checked(transit_station_behavior_bind(client, binding, &session));
    transit_station_catalog_client_destroy(client);
    transit_station_progress state;
    checked(transit_station_behavior_inspect(session, &state));
    assert(!state.completed);
    transit_station_step_result result = TRANSIT_STATION_RECOVERING;
    bool stop = !strcmp(ctx.schedule, "stop"), exception = !strcmp(ctx.schedule, "exception"), poison = !strcmp(ctx.schedule, "poison");
    transit_sdk_error status = {0};
    for (size_t i = 0; i < 16 && result == TRANSIT_STATION_RECOVERING; ++i) {
        status = transit_station_behavior_step(session, stop ? TRANSIT_STATION_STOP : TRANSIT_STATION_BLOCK_INPUT, handle, &ctx, &result);
        if (status.kind != TRANSIT_SDK_OK) break;
    }
    if (!ctx.calls && status.kind != TRANSIT_SDK_OK)
        checked(status);
    assert(ctx.calls == 1);
    checked(transit_station_behavior_inspect(session, &state));
    if (stop || exception) {
        assert((stop && status.kind == TRANSIT_SDK_UNKNOWN_OUTCOME) ||
               (status.kind == TRANSIT_SDK_HANDLER_ERROR && !strcmp(status.phase, "application")));
        assert(!state.completed && (stop || state.blocked));
    } else {
        checked(status);
        assert(result == (poison ? TRANSIT_STATION_BLOCKED : TRANSIT_STATION_COMMITTED));
        assert(state.completed == (poison ? 0u : 1u) && state.blocked == poison);
    }
    if (!strcmp(ctx.schedule, "large")) {
        transit_sdk_buffer first, second;
        checked(transit_station_behavior_release_input(session, ctx.claim_turn, &first));
        checked(transit_station_behavior_release_input(session, ctx.claim_turn, &second));
        assert(first.size == second.size && !memcmp(first.data, second.data, first.size));
        transit_sdk_buffer_release(&first);
        transit_sdk_buffer_release(&second);
    }
    assert(transit_station_turn_put(ctx.retained, string_bytes("late"), string_bytes("invalid")).kind ==
           TRANSIT_SDK_TURN_EXPIRED);
    transit_station_behavior_destroy(session);
    transit_station_turn_release(ctx.retained);
    transit_station_binding_destroy(binding);
    return 0;
}
