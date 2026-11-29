#include <transit/capture.h>
#include <transit/unified_query.h>
#include <assert.h>
#include <stdint.h>
#include <string.h>
#ifndef transit_station_behavior_bind
#error Station C symbols must include the shared definition
#endif

int main(void) {
    const char *retired = "{\"version\":1,\"pid\":17,\"generation\":0}";
    transit_sdk_bytes bytes = {(const uint8_t *)retired, strlen(retired)};
    transit_station_binding *binding = (void *)(uintptr_t)1;
    assert(transit_station_binding_restore(bytes, &binding).kind != TRANSIT_SDK_OK && !binding);
    transit_station_capture_request *request = (void *)(uintptr_t)1;
    assert(transit_station_capture_request_restore(bytes, &request).kind != TRANSIT_SDK_OK && !request);
    transit_station_capture *capture = (void *)(uintptr_t)1;
    assert(transit_station_capture_restore(bytes, &capture).kind != TRANSIT_SDK_OK && !capture);
    transit_station_replay *reader = (void *)(uintptr_t)1;
    assert(transit_station_replay_open(NULL, NULL, (transit_capture_digest){{0}}, TRANSIT_CAPTURE_RECORDED, &reader)
                   .kind != TRANSIT_SDK_OK &&
           !reader);
    transit_document_basis basis = {.document = {{1}}, .merge_epoch = 1, .byte_limit = 65536};
    transit_document_edit change = {.kind = TRANSIT_DOC_ERASE, .as.erase = {.start = 0, .end = 1}};
    transit_document_causal edits = {.replica = {{42}}, .sequence = 1, .edits = &change, .edit_count = 1};
    assert(transit_station_turn_document_causal(NULL, basis, &edits).kind == TRANSIT_SDK_INVALID_ARGUMENT);
    return 0;
}
