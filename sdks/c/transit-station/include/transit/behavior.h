#ifndef TRANSIT_SDK_STATION_BEHAVIOR_H
#define TRANSIT_SDK_STATION_BEHAVIOR_H
#include <transit/catalog.h>
#include <transit/document_change.h>
#ifdef __cplusplus
extern "C" {
#endif

typedef struct transit_station_binding transit_station_binding;
typedef struct transit_station_behavior transit_station_behavior;
typedef struct transit_station_turn transit_station_turn;
typedef enum transit_station_step_result {
    TRANSIT_STATION_IDLE,
    TRANSIT_STATION_COMMITTED,
    TRANSIT_STATION_RECOVERING,
    TRANSIT_STATION_BLOCKED
} transit_station_step_result;
typedef enum transit_station_failure { TRANSIT_STATION_BLOCK_INPUT, TRANSIT_STATION_STOP } transit_station_failure;
typedef enum transit_station_input_kind {
    TRANSIT_STATION_CAST,
    TRANSIT_STATION_CALL,
    TRANSIT_STATION_REPLY,
    TRANSIT_STATION_CANCEL,
    TRANSIT_STATION_TIMEOUT
} transit_station_input_kind;
typedef struct transit_station_operation {
    transit_station_catalog_scope scope;
    uint64_t principal, operation;
} transit_station_operation;
typedef struct transit_station_partition {
    transit_station_catalog_interpretation interpretation;
    uint32_t partition;
} transit_station_partition;
typedef enum transit_station_origin_kind {
    TRANSIT_ORIGIN_NONE,
    TRANSIT_ORIGIN_EXTERNAL,
    TRANSIT_ORIGIN_OBSERVER,
    TRANSIT_ORIGIN_ACTOR
} transit_station_origin_kind;
typedef struct transit_station_message_origin {
    transit_station_origin_kind kind;
    uint64_t principal, realm, pid, generation;
    uint32_t code;
    bool has_workload;
    uint8_t workload[32];
    transit_station_operation transaction;
} transit_station_message_origin;
typedef struct transit_station_input {
    transit_station_input_kind kind;
    uint64_t turn, claim_turn, correlation;
    transit_sdk_bytes body;
    transit_station_partition queue;
    transit_station_operation operation;
    uint32_t ordinal;
    transit_station_message_origin origin;
} transit_station_input;
typedef struct transit_station_progress {
    uint64_t next_turn, completed;
    bool initialized, blocked, retired;
} transit_station_progress;
typedef transit_sdk_error (*transit_station_callback)(void *context, transit_station_turn *,
                                                      const transit_station_input *);
typedef struct transit_station_parameter {
    const transit_logical_type_view *type;
    const transit_logical_atom *value;
} transit_station_parameter;

/* Bind the original activation once per signed catalog handle. The binding's
 * bytes and the session outlive the buffer or caller handle that created them. */
transit_sdk_error transit_station_binding_restore(transit_sdk_bytes, transit_station_binding **);
transit_sdk_error transit_station_binding_connection(const transit_station_binding *,
                                                     transit_station_catalog_connection *, uint64_t *principal);
/* The Table name is borrowed until the original binding is destroyed. */
transit_sdk_error transit_station_binding_actor(const transit_station_binding *, uint64_t *pid,
                                                const char **table_name);
transit_sdk_error transit_station_binding_export(const transit_station_binding *, transit_sdk_buffer *);
void transit_station_binding_destroy(transit_station_binding *);
transit_sdk_error transit_station_behavior_bind(transit_station_catalog_client *, const transit_station_binding *,
                                                transit_station_behavior **);
transit_sdk_error transit_station_behavior_bootstrap(transit_station_behavior *);
transit_sdk_error transit_station_behavior_inspect(transit_station_behavior *, transit_station_progress *);
transit_sdk_error transit_station_behavior_step(transit_station_behavior *, transit_station_failure,
                                                transit_station_callback, void *context, transit_station_step_result *);
transit_sdk_error transit_station_behavior_retry_blocked(transit_station_behavior *);
transit_sdk_error transit_station_behavior_release_input(transit_station_behavior *, uint64_t claim_turn,
                                                         transit_sdk_buffer *receipt);
void transit_station_behavior_destroy(transit_station_behavior *);

/* The callback owns settlement. Retain a turn before keeping a pointer beyond
 * the callback. A retained turn rejects late work and work from another thread. */
void transit_station_turn_retain(transit_station_turn *);
void transit_station_turn_release(transit_station_turn *);
transit_sdk_error transit_station_turn_get(transit_station_turn *, transit_sdk_bytes key, bool *found,
                                           transit_sdk_buffer *value);
transit_sdk_error transit_station_turn_put(transit_station_turn *, transit_sdk_bytes key, transit_sdk_bytes value);
transit_sdk_error transit_station_turn_delete(transit_station_turn *, transit_sdk_bytes key);
transit_sdk_error transit_station_turn_journal(transit_station_turn *, transit_sdk_bytes);
transit_sdk_error transit_station_turn_emit(transit_station_turn *, transit_sdk_bytes);
transit_sdk_error transit_station_turn_table(transit_station_turn *, const char *sql, const transit_station_parameter *,
                                             size_t count);

typedef struct transit_station_row_cell {
    transit_logical_field field;
    transit_logical_cell_view cell;
} transit_station_row_cell;
typedef struct transit_station_row transit_station_row;
transit_sdk_error transit_station_turn_read_table(transit_station_turn *, const transit_station_row_cell *key,
                                                  size_t count, transit_station_row **out);
transit_sdk_error transit_station_row_get(const transit_station_row *, const transit_station_row_cell **cells,
                                          size_t *count);
void transit_station_row_destroy(transit_station_row *);

typedef struct transit_station_document_head transit_station_document_head;
typedef struct transit_station_document_version {
    transit_document_id document;
    uint64_t merge_epoch, retained_from, revision;
    bool deleted;
    uint64_t deleted_revision;
    uint16_t unresolved_conflicts;
} transit_station_document_version;
/* A missing head returns OK and NULL. Delete consumes the exact observed live cut. */
transit_sdk_error transit_station_turn_document_head(transit_station_turn *, transit_document_id,
                                                     transit_station_document_head **out);
transit_sdk_error transit_station_document_head_get(const transit_station_document_head *,
                                                    transit_station_document_version *);
void transit_station_document_head_destroy(transit_station_document_head *);
transit_sdk_error transit_station_turn_document_delete(transit_station_turn *, const transit_station_document_head *);
transit_sdk_error transit_station_turn_document_causal(transit_station_turn *, transit_document_basis,
                                                       const transit_document_causal *);
transit_sdk_error transit_station_turn_document_ordered(transit_station_turn *, transit_document_basis,
                                                        const transit_document_ordered *);
transit_sdk_error transit_station_turn_cast(transit_station_turn *, const transit_station_binding *peer,
                                            transit_sdk_bytes payload);
transit_sdk_error transit_station_turn_call(transit_station_turn *, const transit_station_binding *peer,
                                            transit_sdk_bytes payload, const uint64_t *deadline_ms,
                                            const uint64_t *observer, uint64_t *correlation);
transit_sdk_error transit_station_turn_reply(transit_station_turn *, const transit_station_binding *peer,
                                             transit_sdk_bytes payload);
typedef enum transit_station_wait_phase {
    TRANSIT_WAIT_WAITING,
    TRANSIT_WAIT_REPLIED,
    TRANSIT_WAIT_TIMED_OUT,
    TRANSIT_WAIT_CANCELLED
} transit_station_wait_phase;
typedef struct transit_station_wait {
    transit_station_wait_phase phase;
    uint64_t target_pid;
    transit_station_partition target_inbox;
    uint64_t deadline_ms, observer, created_turn, resolution_turn;
} transit_station_wait;
transit_sdk_error transit_station_turn_waiting(transit_station_turn *, uint64_t correlation, bool *found,
                                               transit_station_wait *);
transit_sdk_error transit_station_turn_cancel_wait(transit_station_turn *, uint64_t correlation);

#ifdef __cplusplus
}
#endif
#endif
