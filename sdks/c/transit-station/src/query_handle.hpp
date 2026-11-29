#pragma once
#include "internal.hpp"

namespace transit::sdk::station_detail {
struct QueryHandle {
    Local local;
    std::unique_ptr<station_query_client, decltype(&::station_unified_query_destroy)> handle;

    explicit QueryHandle(const char *directory)
        : local(directory), handle(nullptr, local.station_unified_query_destroy) {}
    void open(const std::string &url, const char *seed_file, const std::string &json) {
        Seed seed(seed_file);
        station_query_client *pointer = nullptr;
        const auto status = local.station_unified_query_create(
            STATION_ABI_VERSION, reinterpret_cast<const uint8_t *>(url.data()), url.size(), seed.data(),
            reinterpret_cast<const uint8_t *>(json.data()), json.size(), &pointer);
        handle.reset(pointer);
        local.raw.check(status, {}, "open-query");
        require(pointer, "query-handle");
    }
    Bytes call(const std::string &action, bool mutation = false) {
        require(action.size() <= TRANSIT_CLIENT_MAX_BODY, "query-action-bound");
        station_buffer *buffer = nullptr;
        const auto status = local.station_unified_query_call(
            handle.get(), reinterpret_cast<const uint8_t *>(action.data()), action.size(), &buffer);
        return local.result(status, buffer, "query-action", mutation);
    }
};
} // namespace transit::sdk::station_detail
