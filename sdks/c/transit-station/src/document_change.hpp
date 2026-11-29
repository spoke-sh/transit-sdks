#pragma once
#include "catalog_internal.hpp"
#include <transit/behavior.h>

namespace transit::sdk::station_detail {
using logical_detail::Json;
Json binary_value(transit_sdk_bytes, size_t limit = 65536);
Bytes read_binary_value(const Json &);
transit_station_operation read_operation(const Json &);
transit_station_partition read_partition(const Json &);
Json apply_work(transit_station_turn *, Json);
std::string document_id(transit_document_id id);
Json document_change(transit_document_basis, const transit_document_causal &);
Json document_change(transit_document_basis, const transit_document_ordered &);
} // namespace transit::sdk::station_detail
