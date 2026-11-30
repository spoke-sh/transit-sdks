#ifndef TRANSIT_TEST_RETAINED_IO_H
#define TRANSIT_TEST_RETAINED_IO_H
#include "catalog_sdk_io.h"
#include <transit/retained.h>
#include <inttypes.h>

static inline void read_digest(const char *hex, uint8_t out[32]) {
    assert(strlen(hex) == 64);
    for (size_t i = 0; i < 32; i++) {
        unsigned int byte;
        assert(sscanf(hex + 2 * i, "%2x", &byte) == 1);
        out[i] = (uint8_t)byte;
    }
}
static inline void write_hex(const uint8_t *data, size_t n) {
    for (size_t i = 0; i < n; i++)
        printf("%02x", data[i]);
}
static inline transit_retained_cursor cursor_args(int argc, char **argv) {
    transit_retained_cursor cursor;
    memset(&cursor, 0, sizeof(cursor));
    if (argc == 21 || argc == 24) {
        cursor.index = number(argv[15]);
        cursor.rows = number(argv[16]);
        cursor.done = number(argv[17]) == 1;
        read_digest(argv[18], cursor.previous);
        read_digest(argv[19], cursor.basis);
        read_digest(argv[20], cursor.schema);
    }
    return cursor;
}
static inline const char *phase_name(transit_retained_outcome phase) {
    switch (phase) {
    case TRANSIT_RETAINED_COMPLETE: return "complete";
    case TRANSIT_RETAINED_CANCELLED: return "cancelled";
    case TRANSIT_RETAINED_REJECTED: return "rejected";
    case TRANSIT_RETAINED_RUNNING: return "running";
    default: abort();
    }
}
static inline void report_page(transit_retained_cursor c, transit_sdk_bytes arrow, uint8_t rows,
                               const uint8_t *first, const uint8_t *second) {
    printf("{\"commitments\":[");
    if (first && second) {
        putchar('"'); write_hex(first, 32); printf("\",\""); write_hex(second, 32); putchar('"');
    }
    printf("],\"arrowHex\":\"");
    write_hex(arrow.data, arrow.size);
    printf("\",\"count\":%u,\"total\":", (unsigned)rows);
    if (c.done)
        printf("\"%" PRIu64 "\"", c.rows);
    else
        printf("null");
    printf(",\"cursor\":{\"index\":\"%" PRIu64 "\",\"rows\":\"%" PRIu64 "\",\"done\":%s,\"previous\":\"", c.index,
           c.rows, c.done ? "true" : "false");
    write_hex(c.previous, 32);
    printf("\",\"basis\":\"");
    write_hex(c.basis, 32);
    printf("\",\"schema\":\"");
    write_hex(c.schema, 32);
    puts("\"}}");
}
#endif
