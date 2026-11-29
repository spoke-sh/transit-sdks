#ifndef TRANSIT_SDK_STATION_H
#define TRANSIT_SDK_STATION_H
#include <transit/client.h>
#include <transit/definition_station.h>
#ifdef __cplusplus
extern "C" {
#endif
typedef struct transit_station_http_request transit_station_http_request;

/* Codec callbacks construct/destroy one max_align_t-aligned application object.
 * On decode failure the callback must leave no constructed object or allocation.
 * encode writes at most capacity bytes and returns the actual byte count. */
typedef struct transit_station_codec {
    const char *type_id;
    uint32_t version;
    size_t max_encoded_bytes, object_bytes;
    void *context;
    transit_sdk_error (*encode)(void *context, const void *value, uint8_t *out, size_t capacity, size_t *written);
    transit_sdk_error (*decode)(void *context, transit_sdk_bytes bytes, void *out);
    void (*destroy)(void *context, void *value);
} transit_station_codec;
transit_sdk_error transit_station_encode_cast(const void *value, const transit_station_codec *codec, const char *native_directory, transit_sdk_buffer *out);

typedef struct transit_station_read_version { uint64_t pid, input; uint8_t index; } transit_station_read_version;
typedef enum transit_station_aggregate { TRANSIT_AGGREGATE_ROWS, TRANSIT_AGGREGATE_COUNT, TRANSIT_AGGREGATE_SUM, TRANSIT_AGGREGATE_COUNT_VALUES } transit_station_aggregate;
typedef enum transit_station_comparison { TRANSIT_COMPARE_EQ, TRANSIT_COMPARE_NE, TRANSIT_COMPARE_LT, TRANSIT_COMPARE_LE, TRANSIT_COMPARE_GT, TRANSIT_COMPARE_GE } transit_station_comparison;
typedef struct transit_station_unified_plan transit_station_unified_plan;
typedef struct transit_station_document_reference {
    transit_sdk_resource resource;
    uint64_t document, epoch; uint32_t type_revision; uint64_t revision;
} transit_station_document_reference;

/* HTTP inputs are borrowed through preparation; the prepared request owns its
 * reference/metadata/body. Secret values never enter these structures. */
typedef enum transit_station_http_method { TRANSIT_HTTP_GET, TRANSIT_HTTP_HEAD, TRANSIT_HTTP_POST, TRANSIT_HTTP_PUT, TRANSIT_HTTP_PATCH, TRANSIT_HTTP_DELETE, TRANSIT_HTTP_OPTIONS } transit_station_http_method;
typedef enum transit_station_http_piece_kind { TRANSIT_HTTP_LITERAL, TRANSIT_HTTP_VARIABLE, TRANSIT_HTTP_SECRET } transit_station_http_piece_kind;
typedef struct transit_station_http_piece {
    transit_station_http_piece_kind kind;
    transit_sdk_bytes name, value;
    uint64_t version;
} transit_station_http_piece;
typedef struct transit_station_http_header { const char *name; const transit_station_http_piece *pieces; size_t count; } transit_station_http_header;
typedef struct transit_station_http_template {
    transit_station_http_method method;
    const transit_station_http_piece *target;
    size_t target_count;
    const transit_station_http_header *headers;
    size_t header_count;
} transit_station_http_template;
typedef struct transit_station_http_options {
    transit_sdk_resource resource;
    uint64_t namespace_id, endpoint_revision, reconcile_before_ms;
    uint32_t max_attempts;
} transit_station_http_options;
typedef struct transit_station_http_request_view {
    transit_sdk_resource resource;
    uint64_t namespace_id;
    transit_sdk_bytes reference, metadata, body;
} transit_station_http_request_view;
/* Select independent evidence; a read never dispatches or resumes work. */
typedef uint32_t transit_station_exchange_diagnostic_kind;
enum { TRANSIT_EXCHANGE_CAPTURE_FAILURE, TRANSIT_EXCHANGE_NATIVE_EFFECT };
typedef enum transit_station_http_phase { TRANSIT_HTTP_OBSERVED, TRANSIT_HTTP_CLOSED_UNKNOWN, TRANSIT_HTTP_NOT_DISPATCHED } transit_station_http_phase;
typedef enum transit_station_http_rejection { TRANSIT_HTTP_DENIED, TRANSIT_HTTP_INVALID_REQUEST, TRANSIT_HTTP_BUSY } transit_station_http_rejection;
/* Integer input keeps unknown values defined across the C/C++ boundary so they
 * can return INVALID_ARGUMENT instead of triggering an invalid enum load. */
typedef uint32_t transit_station_http_followup_reason;
enum { TRANSIT_HTTP_RETRY, TRANSIT_HTTP_REDIRECT, TRANSIT_HTTP_RECONCILE, TRANSIT_HTTP_CANCEL };
typedef struct transit_station_http_outcome {
    bool rejected;
    transit_station_http_rejection rejection;
    transit_station_http_phase phase;
    transit_sdk_resource resource;
    uint64_t exchange, effect, attempt;
    uint16_t status; /* Zero unless observed. HTTP status is not business success. */
    size_t reference_size; /* Zero unless complete; not a bearer grant. */
    uint8_t reference[256];
    transit_sdk_diagnostic diagnostic;
} transit_station_http_outcome;
typedef struct transit_station_http_released {
    transit_sdk_resource resource;
    uint64_t exchange;
} transit_station_http_released;
transit_sdk_error transit_station_http_prepare(const transit_station_http_template *request, transit_sdk_bytes body, const transit_station_http_options *options, const char *native_directory, transit_station_http_request **out);
transit_sdk_error transit_station_http_request_inspect(const transit_station_http_request *request, transit_station_http_request_view *out);
void transit_station_http_request_destroy(transit_station_http_request *request);
transit_sdk_error transit_station_http_decode(uint64_t realm, transit_sdk_bytes bytes, const char *native_directory, transit_station_http_outcome *out);
transit_sdk_error transit_station_http_decode_released(uint64_t realm, transit_sdk_bytes bytes, const char *native_directory, transit_station_http_released *out);

typedef struct transit_station_grpc_request transit_station_grpc_request;
typedef uint32_t transit_station_grpc_shape;
enum { TRANSIT_GRPC_UNARY, TRANSIT_GRPC_SERVER_STREAMING, TRANSIT_GRPC_CLIENT_STREAMING, TRANSIT_GRPC_BIDI };
typedef struct transit_station_grpc_method {
    char path[513];
    transit_station_grpc_shape shape;
    uint8_t descriptor_digest[32];
} transit_station_grpc_method;
typedef struct transit_station_grpc_metadata {
    const char *name;
    bool secret;
    transit_sdk_bytes bytes; /* Literal original bytes; -bin encoding belongs to Zig. */
    const char *binding;
    uint64_t version;
} transit_station_grpc_metadata;
typedef struct transit_station_grpc_template {
    transit_station_grpc_method method;
    const transit_station_grpc_metadata *metadata;
    size_t metadata_count;
} transit_station_grpc_template;
typedef struct transit_station_grpc_options {
    transit_sdk_resource resource;
    uint64_t namespace_id, endpoint_revision, reconcile_before_ms;
    uint32_t max_attempts;
} transit_station_grpc_options;
transit_sdk_error transit_station_grpc_method_bind(transit_sdk_bytes descriptor, const char *path, const char *native_directory, transit_station_grpc_method *out);
typedef struct transit_station_grpc_request_view {
    transit_sdk_resource resource;
    uint64_t namespace_id;
    transit_sdk_bytes reference, metadata, batch;
} transit_station_grpc_request_view;
typedef enum transit_station_grpc_phase { TRANSIT_GRPC_OBSERVED, TRANSIT_GRPC_CLOSED_UNKNOWN, TRANSIT_GRPC_NOT_DISPATCHED } transit_station_grpc_phase;
typedef enum transit_station_grpc_rejection { TRANSIT_GRPC_DENIED, TRANSIT_GRPC_INVALID_REQUEST, TRANSIT_GRPC_BUSY } transit_station_grpc_rejection;
typedef struct transit_station_grpc_outcome {
    bool rejected;
    transit_station_grpc_rejection rejection;
    transit_station_grpc_phase phase;
    transit_sdk_resource resource;
    uint64_t exchange, effect, attempt;
    uint32_t status; /* Meaningful only when has_status is true; zero means OK. */
    bool has_status;
    size_t reference_size; /* Zero unless complete; not a bearer grant. */
    uint8_t reference[256];
    transit_sdk_diagnostic diagnostic;
} transit_station_grpc_outcome;
typedef struct transit_station_grpc_released {
    transit_sdk_resource resource;
    uint64_t exchange;
} transit_station_grpc_released;
transit_sdk_error transit_station_grpc_prepare(const transit_station_grpc_template *request, const transit_sdk_bytes *messages, size_t message_count, const transit_station_grpc_options *options, const char *native_directory, transit_station_grpc_request **out);
transit_sdk_error transit_station_grpc_request_inspect(const transit_station_grpc_request *request, transit_station_grpc_request_view *out);
void transit_station_grpc_request_destroy(transit_station_grpc_request *request);
transit_sdk_error transit_station_grpc_decode(uint64_t realm, transit_sdk_bytes bytes, const char *native_directory, transit_station_grpc_outcome *out);
transit_sdk_error transit_station_grpc_decode_released(uint64_t realm, transit_sdk_bytes bytes, const char *native_directory, transit_station_grpc_released *out);

#ifdef __cplusplus
}
#endif
#endif
