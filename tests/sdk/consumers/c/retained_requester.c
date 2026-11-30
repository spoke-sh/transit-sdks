#include "retained_io.h"
int main(int argc, char **argv) {
    const transit_retained_kind kind = source_kind(&argc,argv);
    assert(argc == 12 || argc == 16 || argc == 15 || argc == 18 || argc == 21 || argc == 24);
    transit_sdk_config config = transit_sdk_growing_config(argv[2]);
    config.timeout_ms = 30000;
    transit_sdk_credential credential = {number(argv[5]), number(argv[6]), argv[4]};
    transit_station_catalog_connection connection = {{{credential.realm, number(argv[7])}, number(argv[8])},
                                                     number(argv[9]),
                                                     number(argv[10]),
                                                     strcmp(argv[11], "-") != 0,
                                                     0};
    if (connection.has_role)
        connection.role = number(argv[11]);
    transit_retained_client *client = NULL;
    checked(transit_retained_open(&config, &credential, connection, argv[3], &client));
    transit_sdk_bytes original = read_saved(".", "input");
    if (!strcmp(argv[1],"prepare_select")) {
        transit_sdk_bytes queue = read_saved(".","queue"), source = read_saved(".","source");
        transit_logical_atom atom = {0};
        atom.kind = TRANSIT_ATOM_BOOLEAN;
        atom.as.boolean = true;
        const transit_logical_atom *parameters[] = {&atom};
        transit_select_publication value;
        checked(transit_retained_prepare_select(client,queue,source,original,parameters,number(argv[16]),select_ids(argc,argv),&value));
        transit_sdk_bytes saved = {value.saved.data, value.saved.size}, slot = {value.slot.data, value.slot.size};
        report_publication(saved,slot,value.database,value.schema,value.object,value.kind);
        transit_sdk_buffer_release(&value.saved);
        transit_sdk_buffer_release(&value.slot);
        free((void *)queue.data);
        free((void *)source.data);
    } else if (!strcmp(argv[1],"publish_select")) {
        transit_select_enqueued receipt;
        checked(transit_retained_publish_select(client,original,&receipt));
        report_enqueued(receipt);
    } else if (!strcmp(argv[1], "send")) {
        transit_retained_result result;
        checked(transit_retained_send(client, original, &result));
        if (result.outcome == TRANSIT_RETAINED_PAGE) {
            transit_sdk_bytes arrow = {result.arrow.data, result.arrow.size};
            report_page(result.cursor, arrow, result.rows, result.has_commitments ? result.commitments[0] : NULL,
                        result.has_commitments ? result.commitments[1] : NULL);
        } else {
            printf("{\"phase\":\"%s\"}\n", phase_name(result.outcome));
        }
        transit_sdk_buffer_release(&result.arrow);
    } else {
        transit_retained_reference ref = {original, number(argv[12]), number(argv[13]), number(argv[14]),
                                          kind};
        transit_sdk_buffer signed_work;
        if (!strcmp(argv[1], "cancel"))
            checked(transit_retained_prepare_cancel(client, &ref, &signed_work));
        else {
            transit_retained_cursor cursor = cursor_args(argc, argv);
            if (argc == 18 || argc == 24) {
                transit_retained_reference second = {original, number(argv[argc-3]), number(argv[argc-2]),
                                                     number(argv[argc-1]), TRANSIT_RETAINED_KV};
                if (!strcmp(argv[1], "status")) checked(transit_retained_prepare_status(client, &ref, &second, &signed_work));
                else checked(transit_retained_prepare_read_pair(client, &ref, &second, &cursor, &signed_work));
            } else if (!strcmp(argv[1], "status")) checked(transit_retained_prepare_status(client, &ref, NULL, &signed_work));
            else checked(transit_retained_prepare_read(client, &ref, &cursor, &signed_work));
        }
        assert(fwrite(signed_work.data, 1, signed_work.size, stdout) == signed_work.size);
        transit_sdk_buffer_release(&signed_work);
    }
    free((void *)original.data);
    transit_retained_destroy(client);
    return 0;
}
