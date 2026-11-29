#include <transit/sdk_examples.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void check(transit_sdk_error e) {
    if (e.kind != TRANSIT_SDK_OK) {
        fprintf(stderr, "Transit %s: %s (SDK %d)\n", e.phase, e.code, (int)e.kind);
        exit(1);
    }
}
static transit_station_binding *binding(const char *path) {
    FILE *file = fopen(path, "rb");
    if (!file) {
        perror("binding");
        exit(1);
    }
    uint8_t data[65537];
    size_t n = fread(data, 1, sizeof(data), file);
    if (!n || n == sizeof(data) || ferror(file)) {
        fclose(file);
        fputs("Invalid binding size\n", stderr);
        exit(1);
    }
    fclose(file);
    transit_station_binding *p = NULL;
    check(transit_station_binding_restore((transit_sdk_bytes){data, n}, &p));
    return p;
}
int main(int argc, char **argv) {
    if (argc != 7) {
        fputs("Usage: transit-c-counter URL service|requester|table SEED_FILE BINDING PEER_BINDING COMMITS\n", stderr);
        return 2;
    }
    transit_station_callback handler;
    if (!strcmp(argv[2], "service"))
        handler = transit_example_counter;
    else if (!strcmp(argv[2], "requester"))
        handler = transit_example_requester;
    else if (!strcmp(argv[2], "table"))
        handler = transit_example_table;
    else
        return 2;
    char *end;
    errno = 0;
    unsigned long long remaining = strtoull(argv[6], &end, 10);
    if (!*argv[6] || argv[6][0] == '-' || *end || errno)
        return 2;
    transit_station_binding *actor = binding(argv[4]), *peer = binding(argv[5]);
    transit_station_catalog_connection connection;
    uint64_t principal;
    check(transit_station_binding_connection(actor, &connection, &principal));
    transit_sdk_config config = transit_sdk_growing_config(argv[1]);
    transit_sdk_credential credential = {connection.scope.resource.realm, principal, argv[3]};
    transit_station_catalog_client *client = NULL;
    check(transit_station_catalog_open(&config, &credential, connection, NULL, &client));
    transit_station_behavior *session = NULL;
    check(transit_station_behavior_bind(client, actor, &session));
    check(transit_station_behavior_bootstrap(session));
    transit_example_context context = {actor, peer, 0};
    while (remaining) {
        transit_station_step_result result;
        check(transit_station_behavior_step(session, TRANSIT_STATION_STOP, handler, &context, &result));
        if (result == TRANSIT_STATION_RECOVERING)
            continue;
        if (result != TRANSIT_STATION_COMMITTED) {
            fprintf(stderr, "Station stopped with step %d\n", (int)result);
            return 1;
        }
        if (context.claim) {
            transit_sdk_buffer receipt;
            check(transit_station_behavior_release_input(session, context.claim, &receipt));
            transit_sdk_buffer_release(&receipt);
        }
        context.claim = 0;
        --remaining;
    }
    transit_station_behavior_destroy(session);
    transit_station_catalog_client_destroy(client);
    transit_station_binding_destroy(peer);
    transit_station_binding_destroy(actor);
    return 0;
}
