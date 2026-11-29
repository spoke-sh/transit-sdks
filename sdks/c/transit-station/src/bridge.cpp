#include "internal.hpp"
#include <charconv>
#include <chrono>

namespace transit::sdk::station_detail {
Local::Local(const char *directory) : raw(directory), library(directory, "libtransit_station.so") {
#define LOAD(name) name = reinterpret_cast<decltype(name)>(library.symbol(#name));
    TRANSIT_STATION_FUNCTIONS(LOAD)
#undef LOAD
    if (station_abi_definition_matches(reinterpret_cast<const uint8_t *>(STATION_ABI_DEFINITION), sizeof(STATION_ABI_DEFINITION) - 1) != 1 || station_abi_version() != STATION_ABI_VERSION) fail(TRANSIT_SDK_INCOMPATIBLE_NATIVE, "station-version");
}
Bytes Local::take(station_buffer *buffer, size_t maximum) const {
    std::unique_ptr<station_buffer, decltype(station_buffer_destroy)> owner(buffer, station_buffer_destroy);
    if (!buffer) return {};
    const auto size = station_buffer_size(buffer); const auto *data = station_buffer_data(buffer);
    if (size > maximum || (!data && size)) fail(TRANSIT_SDK_INCOMPATIBLE_NATIVE, "station-buffer");
    return size ? Bytes(data, data + size) : Bytes{};
}
Bytes Local::result(uint32_t status, station_buffer *buffer, const char *phase, bool mutation, size_t maximum) const {
    Bytes value;
    try { value = take(buffer, maximum); }
    catch (...) { fail(mutation ? TRANSIT_SDK_UNKNOWN_OUTCOME : TRANSIT_SDK_READ_FAILED, phase); }
    try { raw.check(status, value, phase); }
    catch (const Failure &) { throw; }
    catch (...) { fail(mutation ? TRANSIT_SDK_UNKNOWN_OUTCOME : TRANSIT_SDK_READ_FAILED, phase); }
    return value;
}
bool exists(const Raw &raw, const Bytes &value, const std::string &path) {
    try { raw.field(value, path); return true; }
    catch (const Failure &error) { if (error.value.kind == TRANSIT_SDK_INCOMPATIBLE_NATIVE) return false; throw; }
}
uint64_t wide(const Raw &raw, const Bytes &value, const std::string &path) {
    const auto text = raw.field(value, path, true); uint64_t result;
    const auto parsed = std::from_chars(text.data(), text.data() + text.size(), result);
    if (parsed.ec != std::errc{} || parsed.ptr != text.data() + text.size() || decimal(result) != text) fail(TRANSIT_SDK_INCOMPATIBLE_NATIVE, "native-u64");
    return result;
}
int64_t signed_number(const Raw &raw, const Bytes &value, const std::string &path) {
    const auto text = raw.field(value, path, true); int64_t result;
    const auto parsed = std::from_chars(text.data(), text.data() + text.size(), result);
    if (parsed.ec != std::errc{} || parsed.ptr != text.data() + text.size() || signed_decimal(result) != text) fail(TRANSIT_SDK_INCOMPATIBLE_NATIVE, "native-i64");
    return result;
}
void digest(const Raw &raw, const Bytes &value, const std::string &path, uint8_t out[32]) {
    const auto array = raw.field(value, path);
    if (array.empty() || array.front() != '[' || exists(raw, value, path + "/32")) fail(TRANSIT_SDK_INCOMPATIBLE_NATIVE, "digest");
    for (size_t i = 0; i < 32; ++i) {
        const auto byte = raw.number(value, path + "/" + decimal(i), true);
        if (byte > 255) fail(TRANSIT_SDK_INCOMPATIBLE_NATIVE, "digest"); out[i] = static_cast<uint8_t>(byte);
    }
}
std::string version(const transit_station_read_version &value) {
    counter(value.pid); counter(value.input);
    return "{\"pid\":" + decimal(value.pid) + ",\"input\":" + decimal(value.input) + ",\"index\":" + decimal(value.index) + "}";
}
transit_station_read_version read_version(const Raw &raw, const Bytes &value, const std::string &path) {
    const auto index = raw.number(value, path + "/index", true);
    if (index > 255) fail(TRANSIT_SDK_INCOMPATIBLE_NATIVE, "read-version");
    return {raw.number(value, path + "/pid"), raw.number(value, path + "/input"), static_cast<uint8_t>(index)};
}
void callback_result(transit_sdk_error error) { if (error.kind != TRANSIT_SDK_OK) throw Failure{error}; }
void codec_contract(const transit_station_codec &codec, size_t bound) {
    if (!codec.type_id || strnlen(codec.type_id, TRANSIT_CLIENT_MAX_BODY + 1) == 0 || strnlen(codec.type_id, TRANSIT_CLIENT_MAX_BODY + 1) > TRANSIT_CLIENT_MAX_BODY ||
        !codec.version || !codec.object_bytes || codec.object_bytes > TRANSIT_CLIENT_MAX_BODY || !codec.max_encoded_bytes || codec.max_encoded_bytes > bound || !codec.encode || !codec.decode)
        fail(TRANSIT_SDK_CODEC_ERROR, "codec-contract");
}
Bytes encode(const transit_station_codec &codec, const void *value, size_t bound) {
    codec_contract(codec, bound); require(value, "codec-value"); Bytes bytes(codec.max_encoded_bytes); size_t written = 0;
    const auto error = boundary([&] { callback_result(codec.encode(codec.context, value, bytes.data(), bytes.size(), &written)); });
    if (error.kind != TRANSIT_SDK_OK || written > bytes.size()) fail(TRANSIT_SDK_CODEC_ERROR, "encode");
    bytes.resize(written); return bytes;
}
}

using namespace transit::sdk::station_detail;
extern "C" transit_sdk_error transit_station_encode_cast(const void *value, const transit_station_codec *codec, const char *native_directory, transit_sdk_buffer *out) {
    Uninterruptible guard; if (out) *out = {};
    return boundary([&] { require(codec && out, "encode-cast"); Worker worker;
        worker.run([&] { Local local(native_directory); const auto bytes = encode(*codec, value, TRANSIT_SDK_STATION_FRAME_PAYLOAD_BYTES);
            station_buffer *buffer = nullptr; const auto status = local.station_frame_encode(1, 0, bytes.data(), bytes.size(), &buffer);
            const auto encoded = local.result(status, buffer, "encode-cast"); *out = owned(unhex(local.raw.field(encoded, "", true), TRANSIT_SDK_STATION_FRAME_BYTES)); });
    });
}
