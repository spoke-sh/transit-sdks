#ifndef TRANSIT_C_SDK_EXAMPLES_H
#define TRANSIT_C_SDK_EXAMPLES_H
#include <transit/station.h>
#include <transit/behavior.h>
#ifdef __cplusplus
extern "C" {
#endif
typedef enum transit_counter_tag { TRANSIT_COUNTER_ADD = 1, TRANSIT_COUNTER_READ = 2, TRANSIT_COUNTER_START = 3, TRANSIT_COUNTER_TOTAL = 4 } transit_counter_tag;
typedef struct transit_counter_message { transit_counter_tag tag; uint64_t value; } transit_counter_message;
typedef enum transit_query_tag { TRANSIT_QUERY_INITIALIZE = 1, TRANSIT_QUERY_INSERT = 2, TRANSIT_QUERY_ROWS = 3, TRANSIT_QUERY_START = 4,
    TRANSIT_QUERY_ADVANCE = 5, TRANSIT_QUERY_NOT_READY = 6, TRANSIT_QUERY_UPDATE = 7, TRANSIT_QUERY_DELETE = 8 } transit_query_tag;
typedef struct transit_query_message { transit_query_tag tag; int64_t key; bool has_value; int64_t value; } transit_query_message;
transit_station_codec transit_example_counter_codec(void);
transit_station_codec transit_example_requester_codec(void);
transit_station_codec transit_example_total_codec(void);
transit_station_codec transit_example_u64_codec(void);
transit_station_codec transit_example_query_codec(void);
transit_station_codec transit_example_query_start_codec(void);
typedef struct transit_example_context {
    const transit_station_binding *binding, *peer;
    uint64_t claim;
} transit_example_context;
transit_sdk_error transit_example_counter(void *, transit_station_turn *, const transit_station_input *);
transit_sdk_error transit_example_requester(void *, transit_station_turn *, const transit_station_input *);
transit_sdk_error transit_example_table(void *, transit_station_turn *, const transit_station_input *);
#ifdef __cplusplus
}
#endif
#endif
