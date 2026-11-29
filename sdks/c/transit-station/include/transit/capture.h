#ifndef TRANSIT_SDK_CAPTURE_H
#define TRANSIT_SDK_CAPTURE_H
#include <transit/behavior.h>
#include <transit/station.h>
#ifdef __cplusplus
extern "C" {
#endif
typedef struct transit_station_capture transit_station_capture;
typedef struct transit_station_capture_request transit_station_capture_request;
typedef struct transit_station_replay transit_station_replay;
typedef enum transit_capture_protocol { TRANSIT_CAPTURE_HTTP = 1, TRANSIT_CAPTURE_GRPC = 2 } transit_capture_protocol;
typedef struct transit_capture_digest {
    uint8_t bytes[32];
} transit_capture_digest;
typedef struct transit_capture_coverage {
    uint32_t members;
    uint64_t bytes;
    transit_capture_digest chain;
} transit_capture_coverage;
typedef struct transit_capture_receipt {
    transit_capture_digest declaration;
    uint32_t ordinal;
    bool last;
} transit_capture_receipt;
typedef struct transit_capture_preparation_failure {
    transit_capture_digest declaration, proposal;
    transit_station_partition queue;
    transit_station_operation operation;
    uint32_t ordinal;
    transit_sdk_diagnostic diagnostic;
} transit_capture_preparation_failure;
typedef enum transit_capture_reason {
    TRANSIT_CAPTURE_RETRY = 1,
    TRANSIT_CAPTURE_REDIRECT,
    TRANSIT_CAPTURE_RECONCILE,
    TRANSIT_CAPTURE_CANCEL
} transit_capture_reason;
typedef struct transit_capture_lineage {
    uint64_t root, parent, child, policy, policy_revision;
    uint32_t ordinal;
    transit_capture_reason reason;
    transit_capture_digest root_digest, parent_digest, child_digest, request_digest;
} transit_capture_lineage;
typedef enum transit_capture_disposition {
    TRANSIT_CAPTURE_OBSERVED,
    TRANSIT_CAPTURE_CLOSED_UNKNOWN,
    TRANSIT_CAPTURE_CANCELLED,
    TRANSIT_CAPTURE_ABANDONED,
    TRANSIT_CAPTURE_NOT_DISPATCHED
} transit_capture_disposition;
typedef struct transit_capture_outcome {
    transit_capture_digest declaration;
    uint64_t effect, attempt;
    transit_capture_disposition disposition;
    transit_capture_coverage coverage;
    bool has_terminal;
    uint32_t terminal_ordinal, terminal_kind, terminal_code;
    bool has_failure;
    char failure_reason[129];
    transit_capture_coverage failure_prefix;
} transit_capture_outcome;
typedef enum transit_capture_policy {
    TRANSIT_CAPTURE_RECORDED,
    TRANSIT_CAPTURE_REQUIRE_UNREDACTED
} transit_capture_policy;
typedef struct transit_replay_item {
    bool complete;
    transit_capture_protocol protocol;
    uint32_t ordinal;
    char kind[65];
    transit_sdk_buffer data;
    uint16_t status;
    transit_capture_coverage coverage;
} transit_replay_item;

/* Restored deployment declarations and prepared requests own all their input.
 * Keep the original request and ordinal until an uncertain preparation settles. */
transit_sdk_error transit_station_capture_restore(transit_sdk_bytes saved, transit_station_capture **out);
transit_sdk_error transit_station_capture_export(const transit_station_capture *, transit_sdk_buffer *);
void transit_station_capture_destroy(transit_station_capture *);
transit_sdk_error transit_station_capture_create(transit_station_catalog_client *, const transit_station_capture *);
transit_sdk_error transit_station_capture_attempts(transit_station_catalog_client *, const transit_station_capture *, uint32_t limit);
/* root_input owns the original Queue record identity on success. Release it with transit_sdk_buffer_release. */
transit_sdk_error transit_station_capture_followup(transit_station_catalog_client *, const transit_station_capture_request *parent,
                                                   transit_capture_reason, const transit_station_capture_request *child,
                                                   transit_capture_lineage *out, transit_sdk_buffer *root_input);
transit_sdk_error transit_station_capture_abandon(transit_station_catalog_client *, const transit_station_capture *);
transit_sdk_error transit_station_capture_retire(transit_station_catalog_client *, const transit_station_capture *);
transit_sdk_error transit_station_capture_http(const transit_station_capture *, transit_sdk_bytes saved_route,
                                               const transit_capture_digest *trust,
                                               const transit_station_http_request *,
                                               transit_station_capture_request **out);
transit_sdk_error transit_station_capture_grpc(const transit_station_capture *, transit_sdk_bytes saved_route,
                                               const transit_capture_digest *trust,
                                               const transit_station_grpc_request *,
                                               transit_station_capture_request **out);
transit_sdk_error transit_station_capture_request_export(const transit_station_capture_request *, transit_sdk_buffer *);
transit_sdk_error transit_station_capture_request_restore(transit_sdk_bytes saved,
                                                          transit_station_capture_request **out);
void transit_station_capture_request_destroy(transit_station_capture_request *);
transit_sdk_error transit_station_capture_preparation_failure(transit_station_catalog_client *,
                                                          const transit_station_capture *, bool *found,
                                                          transit_capture_preparation_failure *out);
transit_sdk_error transit_station_turn_complete_preparation(transit_station_turn *, const transit_station_capture *,
                                                          transit_capture_preparation_failure *out);
transit_sdk_error transit_station_capture_prepare_member(transit_station_catalog_client *,
                                                         const transit_station_capture_request *, uint32_t ordinal,
                                                         transit_capture_receipt *);
transit_sdk_error transit_station_turn_freeze_request(transit_station_turn *, const transit_station_capture *);
transit_sdk_error transit_station_turn_complete_caller(transit_station_turn *, const transit_station_capture *,
                                                       transit_capture_outcome *);

transit_sdk_error transit_station_replay_open(transit_station_catalog_client *, const transit_station_capture *,
                                              transit_capture_digest chain, transit_capture_policy,
                                              transit_station_replay **out);
transit_sdk_error transit_station_replay_coverage(const transit_station_replay *, transit_capture_coverage *out);
/* Each member owns its data. Release the data before reusing the output.
 * A complete item carries verified coverage and the protocol's terminal status. */
transit_sdk_error transit_station_replay_read(transit_station_replay *, transit_replay_item *);
transit_sdk_error transit_station_replay_close(transit_station_replay *);
void transit_station_replay_destroy(transit_station_replay *);
#ifdef __cplusplus
}
#endif
#endif
