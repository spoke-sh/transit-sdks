#ifndef TRANSIT_SDK_DOCUMENT_CHANGE_H
#define TRANSIT_SDK_DOCUMENT_CHANGE_H
#include <transit/client.h>
#include <transit/definition_station.h>
#ifdef __cplusplus
extern "C" {
#endif

typedef struct transit_document_id {
    uint8_t bytes[16];
} transit_document_id;
typedef struct transit_document_dot {
    transit_document_id replica;
    uint64_t sequence;
    uint16_t ordinal;
} transit_document_dot;
typedef enum transit_document_scalar_kind {
    TRANSIT_DOC_NULL,
    TRANSIT_DOC_MAP,
    TRANSIT_DOC_LIST,
    TRANSIT_DOC_TEXT,
    TRANSIT_DOC_BOOL,
    TRANSIT_DOC_SIGNED,
    TRANSIT_DOC_UNSIGNED,
    TRANSIT_DOC_FLOAT,
    TRANSIT_DOC_STRING,
    TRANSIT_DOC_BINARY
} transit_document_scalar_kind;
typedef struct transit_document_scalar {
    transit_document_scalar_kind kind;
    union {
        bool boolean;
        int64_t signed_value;
        uint64_t unsigned_value;
        double real;
        transit_sdk_bytes bytes;
    } as;
} transit_document_scalar;
typedef enum transit_document_edit_kind {
    TRANSIT_DOC_FIELD,
    TRANSIT_DOC_INSERT,
    TRANSIT_DOC_SET,
    TRANSIT_DOC_ERASE
} transit_document_edit_kind;
typedef struct transit_document_edit {
    transit_document_edit_kind kind;
    transit_document_dot object;
    const transit_document_scalar *value;
    const transit_document_dot *observed;
    size_t observed_count;
    union {
        transit_sdk_bytes field;
        struct {
            transit_document_dot anchor;
            uint32_t offset;
        } insert;
        transit_document_dot element;
        struct {
            transit_document_dot span;
            uint32_t start, end;
        } erase;
    } as;
} transit_document_edit;
typedef struct transit_document_causal {
    transit_document_id replica;
    uint64_t sequence;
    const transit_document_edit *edits;
    size_t edit_count;
} transit_document_causal;
typedef enum transit_document_node_kind {
    TRANSIT_DOC_NODE_MAP,
    TRANSIT_DOC_NODE_LIST,
    TRANSIT_DOC_NODE_ELEMENT,
    TRANSIT_DOC_NODE_ATTRIBUTE,
    TRANSIT_DOC_NODE_STRING,
    TRANSIT_DOC_NODE_BINARY,
    TRANSIT_DOC_NODE_NUMBER,
    TRANSIT_DOC_NODE_BOOLEAN,
    TRANSIT_DOC_NODE_SIGNED,
    TRANSIT_DOC_NODE_UNSIGNED,
    TRANSIT_DOC_NODE_FLOAT,
    TRANSIT_DOC_NODE_NULL,
    TRANSIT_DOC_NODE_MISSING,
    TRANSIT_DOC_NODE_TYPE_ERROR,
    TRANSIT_DOC_NODE_CONFLICT,
    TRANSIT_DOC_NODE_TEXT,
    TRANSIT_DOC_NODE_COMMENT,
    TRANSIT_DOC_NODE_PROCESSING_INSTRUCTION
} transit_document_node_kind;
typedef struct transit_document_span {
    uint64_t part, start, end;
} transit_document_span;
typedef struct transit_document_node {
    uint32_t depth;
    transit_document_node_kind kind;
    transit_sdk_bytes name, value;
    const transit_document_span *span;
} transit_document_node;
typedef struct transit_document_part {
    uint64_t id;
    transit_sdk_bytes content;
} transit_document_part;
typedef struct transit_document_ordered {
    const uint32_t *path;
    size_t path_count;
    const transit_document_part *parts;
    size_t part_count;
    const transit_document_node *nodes;
    size_t node_count;
} transit_document_ordered;
typedef struct transit_document_basis {
    transit_document_id document;
    uint64_t merge_epoch, base_revision;
    uint32_t byte_limit;
} transit_document_basis;

#ifdef __cplusplus
}
#endif
#endif
