#pragma once
#include "catalog_internal.hpp"
#include <transit/document_change.h>

namespace transit::sdk::station_detail {
using logical_detail::Json;
Json binary_value(transit_sdk_bytes);
std::string document_id(transit_document_id id);
Json document_change(transit_document_basis, const transit_document_causal &);
Json document_change(transit_document_basis, const transit_document_ordered &);
}
