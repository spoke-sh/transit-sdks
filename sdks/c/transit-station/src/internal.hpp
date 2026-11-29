#pragma once
#include <transit/station.h>
#include <transit/internal/support.hpp>
#include <transit_station.h>
#include <atomic>
#include <optional>
#include <thread>

namespace transit::sdk::station_detail {
using namespace internal;
#define TRANSIT_STATION_FUNCTIONS(X) \
    X(station_abi_definition_matches) X(station_abi_version) X(station_frame_encode) \
    X(station_buffer_data) X(station_buffer_size) X(station_buffer_destroy) \
    X(station_grpc_codec) X(station_http_codec) X(station_document_codec) X(station_logical_codec) \
    X(station_unified_query_codec) X(station_unified_query_create) X(station_unified_query_call) X(station_unified_query_destroy) \
    X(station_catalog_create) X(station_catalog_call) X(station_catalog_destroy) \
    X(station_behavior_call) X(station_capture_call) X(station_replay_call)
struct Local {
    Raw raw;
    Library library;
#define DECLARE(name) decltype(&::name) name;
    TRANSIT_STATION_FUNCTIONS(DECLARE)
#undef DECLARE
    explicit Local(const char *directory);
    Bytes take(station_buffer *buffer, size_t maximum = TRANSIT_CLIENT_MAX_BODY) const;
    Bytes result(uint32_t status, station_buffer *buffer, const char *phase, bool mutation = false, size_t maximum = TRANSIT_CLIENT_MAX_BODY) const;
};
inline transit_sdk_diagnostic diagnostic(const Raw &raw, const Bytes &value, const std::string &path) {
    const auto text = raw.field(value, path);
    require(text.size() <= 32768 && raw.transit_diagnostic_validate(reinterpret_cast<const uint8_t *>(text.data()), text.size()) == 1, "invalid-diagnostic");
    transit_sdk_diagnostic result{};
    result.size = text.size();
    std::copy(text.begin(), text.end(), result.json);
    return result;
}
inline Bytes json(const std::string &text) { return Bytes(text.begin(), text.end()); }
inline std::string decimal(uint64_t value) { return std::to_string(value); }
inline std::string signed_decimal(int64_t value) { return std::to_string(value); }
bool exists(const Raw &raw, const Bytes &value, const std::string &path);
uint64_t wide(const Raw &raw, const Bytes &value, const std::string &path);
int64_t signed_number(const Raw &raw, const Bytes &value, const std::string &path);
void digest(const Raw &raw, const Bytes &value, const std::string &path, uint8_t out[32]);
std::string version(const transit_station_read_version &value);
transit_station_read_version read_version(const Raw &raw, const Bytes &value, const std::string &path);
Bytes encode(const transit_station_codec &, const void *, size_t);
}
struct transit_station_http_request {
    transit_sdk_resource resource{};
    uint64_t namespace_id{};
    transit::sdk::internal::Bytes reference, metadata, body;
};
struct transit_station_grpc_request {
    transit_sdk_resource resource{};
    uint64_t namespace_id{};
    transit::sdk::internal::Bytes reference, metadata, batch;
};
