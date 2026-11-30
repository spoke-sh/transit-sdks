#ifndef TRANSIT_STATION_RETAINED_H
#define TRANSIT_STATION_RETAINED_H
#include <transit/catalog.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct transit_retained_client transit_retained_client;
typedef enum transit_retained_kind {
    TRANSIT_RETAINED_TABLE,
    TRANSIT_RETAINED_KV,
    TRANSIT_RETAINED_DOCUMENT
} transit_retained_kind;

/* Slot borrows the original serialized result identity for the call. */
typedef struct transit_retained_reference {
    transit_sdk_bytes slot;
    uint64_t database, schema, object;
    transit_retained_kind kind;
} transit_retained_reference;

/* Zero initialization is the initial cursor. A noninitial cursor carries
 * both the verified source basis and the logical schema digest. */
typedef struct transit_retained_cursor {
    uint64_t index, rows;
    uint8_t previous[32], basis[32], schema[32];
    bool done;
} transit_retained_cursor;

typedef struct transit_select_operations {
    /* The separate release identity is required for Documents. Use zero for Table and KV. */
    uint64_t job, pin, release, append;
} transit_select_operations;

/* On success the caller owns both buffers. Release each with transit_sdk_buffer_release. */
typedef struct transit_select_publication {
    transit_sdk_buffer saved, slot;
    uint64_t database, schema, object;
    transit_retained_kind kind;
} transit_select_publication;
typedef struct transit_select_enqueued {
    uint64_t operation, first, next;
    transit_station_catalog_position accepted;
} transit_select_enqueued;

typedef enum transit_retained_outcome {
    TRANSIT_RETAINED_PAGE,
    TRANSIT_RETAINED_COMPLETE,
    TRANSIT_RETAINED_CANCELLED,
    TRANSIT_RETAINED_RUNNING,
    TRANSIT_RETAINED_REJECTED
} transit_retained_outcome;
typedef struct transit_retained_result {
    transit_retained_outcome outcome;
    transit_retained_cursor cursor;
    transit_sdk_buffer arrow;
    uint8_t rows;
    bool has_commitments;
    uint8_t commitments[2][32];
} transit_retained_result;

transit_sdk_error transit_retained_open(const transit_sdk_config *, const transit_sdk_credential *,
                                        transit_station_catalog_connection, const char *result_url,
                                        transit_retained_client **);
void transit_retained_destroy(transit_retained_client *);

/* Queue and source contain the registered declarations. A null parameter entry means SQL NULL. */
transit_sdk_error transit_retained_prepare_select(transit_retained_client *, transit_sdk_bytes queue,
    transit_sdk_bytes source, transit_sdk_bytes sql, const transit_logical_atom *const *parameters,
    size_t parameter_count, transit_select_operations, transit_select_publication *);
/* The saved publication remains owned by the caller through an uncertain outcome. */
transit_sdk_error transit_retained_publish_select(transit_retained_client *, transit_sdk_bytes saved,
    transit_select_enqueued *);

/* The caller owns the signed bytes. Persist them before sending and recover
 * an uncertain cancellation using the exact original. Release signed bytes
 * and successful result.arrow with transit_sdk_buffer_release. */
transit_sdk_error transit_retained_prepare_read(transit_retained_client *, const transit_retained_reference *,
                                                const transit_retained_cursor *, transit_sdk_buffer *signed_bytes);
transit_sdk_error transit_retained_prepare_read_pair(transit_retained_client *, const transit_retained_reference *,
                                                    const transit_retained_reference *, const transit_retained_cursor *,
                                                    transit_sdk_buffer *);
/* Supply the ordered original source(s). second may be NULL for a single source. */
transit_sdk_error transit_retained_prepare_status(transit_retained_client *, const transit_retained_reference *first,
                                                 const transit_retained_reference *second, transit_sdk_buffer *);
transit_sdk_error transit_retained_prepare_cancel(transit_retained_client *, const transit_retained_reference *,
                                                  transit_sdk_buffer *signed_bytes);
transit_sdk_error transit_retained_send(transit_retained_client *, transit_sdk_bytes signed_bytes,
                                        transit_retained_result *);

#ifdef __cplusplus
}
#endif
#endif
