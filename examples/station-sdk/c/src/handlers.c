#include <transit/sdk_examples.h>
#include <stdio.h>
#include <string.h>

static transit_sdk_bytes literal(const char *s) { return (transit_sdk_bytes){(const uint8_t *)s, strlen(s)}; }
static transit_sdk_error invalid(void) { return (transit_sdk_error){.kind = TRANSIT_SDK_HANDLER_ERROR}; }
#define TRY(operation)                                                                                                 \
    do {                                                                                                               \
        transit_sdk_error e = (operation);                                                                             \
        if (e.kind != TRANSIT_SDK_OK)                                                                                  \
            return e;                                                                                                  \
    } while (0)
static transit_sdk_error load(transit_station_turn *turn, const char *key, bool *found, uint64_t *number) {
    transit_sdk_buffer bytes = {0};
    TRY(transit_station_turn_get(turn, literal(key), found, &bytes));
    if (!*found) {
        *number = 0;
        return (transit_sdk_error){0};
    }
    transit_station_codec codec = transit_example_u64_codec();
    transit_sdk_error e = codec.decode(codec.context, (transit_sdk_bytes){bytes.data, bytes.size}, number);
    transit_sdk_buffer_release(&bytes);
    return e;
}
static transit_sdk_error save(transit_station_turn *turn, const char *key, uint64_t value) {
    uint8_t data[12];
    size_t n;
    transit_station_codec codec = transit_example_u64_codec();
    TRY(codec.encode(codec.context, &value, data, sizeof(data), &n));
    return transit_station_turn_put(turn, literal(key), (transit_sdk_bytes){data, n});
}
static transit_sdk_error message(transit_station_codec codec, transit_counter_tag tag, uint64_t number,
                                 uint8_t data[13], transit_sdk_bytes *bytes) {
    const transit_counter_message value = {tag, number};
    size_t n;
    TRY(codec.encode(codec.context, &value, data, 13, &n));
    *bytes = (transit_sdk_bytes){data, n};
    return (transit_sdk_error){0};
}
static bool from_peer(const transit_station_input *input, const transit_station_binding *peer) {
    uint64_t pid;
    const char *name;
    transit_sdk_error e = transit_station_binding_actor(peer, &pid, &name);
    return e.kind == TRANSIT_SDK_OK && input->origin.kind == TRANSIT_ORIGIN_ACTOR && input->origin.pid == pid;
}
transit_sdk_error transit_example_counter(void *context, transit_station_turn *turn,
                                          const transit_station_input *input) {
    transit_example_context *c = context;
    c->claim = input->claim_turn;
    transit_station_codec codec = transit_example_counter_codec();
    transit_counter_message decoded;
    TRY(codec.decode(codec.context, input->body, &decoded));
    bool found;
    uint64_t total;
    TRY(load(turn, "total", &found, &total));
    if (input->kind == TRANSIT_STATION_CAST && decoded.tag == TRANSIT_COUNTER_ADD) {
        if (UINT64_MAX - total < decoded.value)
            return invalid();
        return save(turn, "total", total + decoded.value);
    }
    if (input->kind == TRANSIT_STATION_CALL && decoded.tag == TRANSIT_COUNTER_READ && from_peer(input, c->peer)) {
        uint8_t data[13];
        transit_sdk_bytes body;
        TRY(message(transit_example_total_codec(), TRANSIT_COUNTER_TOTAL, total, data, &body));
        return transit_station_turn_reply(turn, c->peer, body);
    }
    return invalid();
}
transit_sdk_error transit_example_requester(void *context, transit_station_turn *turn,
                                            const transit_station_input *input) {
    transit_example_context *c = context;
    c->claim = input->claim_turn;
    transit_station_codec codec = transit_example_requester_codec();
    transit_counter_message decoded;
    TRY(codec.decode(codec.context, input->body, &decoded));
    bool found;
    uint64_t correlation;
    TRY(load(turn, "request", &found, &correlation));
    if (input->kind == TRANSIT_STATION_CAST && decoded.tag == TRANSIT_COUNTER_START && !found) {
        uint8_t data[13];
        transit_sdk_bytes body;
        TRY(message(transit_example_counter_codec(), TRANSIT_COUNTER_READ, 0, data, &body));
        TRY(transit_station_turn_call(turn, c->peer, body, NULL, NULL, &correlation));
        return save(turn, "request", correlation);
    }
    if (input->kind == TRANSIT_STATION_REPLY && decoded.tag == TRANSIT_COUNTER_TOTAL && found &&
        correlation == input->correlation && from_peer(input, c->peer))
        return save(turn, "observed", decoded.value);
    return invalid();
}
transit_sdk_error transit_example_table(void *context, transit_station_turn *turn, const transit_station_input *input) {
    transit_example_context *c = context;
    c->claim = input->claim_turn;
    if (input->kind != TRANSIT_STATION_CAST)
        return invalid();
    transit_station_codec codec = transit_example_query_codec();
    transit_query_message change;
    TRY(codec.decode(codec.context, input->body, &change));
    uint64_t pid;
    const char *name;
    TRY(transit_station_binding_actor(c->binding, &pid, &name));
    char quoted[130];
    size_t used = 0;
    quoted[used++] = '"';
    for (const char *p = name; *p; ++p) {
        if (used + 3 >= sizeof(quoted))
            return invalid();
        if (*p == '"')
            quoted[used++] = '"';
        quoted[used++] = *p;
    }
    quoted[used++] = '"';
    quoted[used] = 0;
    const char *format;
    switch (change.tag) {
    case TRANSIT_QUERY_INSERT:
        format = "INSERT INTO %s (id,value) VALUES ($1,$2)";
        break;
    case TRANSIT_QUERY_UPDATE:
        format = "UPDATE %s SET value=$2 WHERE id=$1";
        break;
    case TRANSIT_QUERY_DELETE:
        format = "DELETE FROM %s WHERE id=$1";
        break;
    default:
        return invalid();
    }
    char sql[256];
    int n = snprintf(sql, sizeof(sql), format, quoted);
    if (n <= 0 || (size_t)n >= sizeof(sql))
        return invalid();
    transit_logical_type_view type = {.kind = TRANSIT_LOGICAL_INT64};
    transit_logical_atom key = {.kind = TRANSIT_ATOM_SIGNED,
                                .as.signed_value = {(uint64_t)change.key, change.key < 0 ? -1 : 0}};
    transit_logical_atom value = {.kind = TRANSIT_ATOM_SIGNED,
                                  .as.signed_value = {(uint64_t)change.value, change.value < 0 ? -1 : 0}};
    transit_station_parameter args[] = {{&type, &key},
                                        {change.has_value ? &type : NULL, change.has_value ? &value : NULL}};
    return transit_station_turn_table(turn, sql, args, change.tag == TRANSIT_QUERY_DELETE ? 1 : 2);
}
