#pragma once
#include <transit/query_values.hpp>
#include <transit/station.h>
#include <algorithm>
#include <array>
#include <cstddef>
#include <type_traits>
namespace transit::sdk::station {
template<class T> class Codec {
public:
    virtual ~Codec() = default;
    virtual const char *type_id() const noexcept = 0;
    virtual uint32_t version() const noexcept = 0;
    virtual size_t max_encoded_bytes() const noexcept = 0;
    virtual Bytes encode(const T &value) const = 0;
    virtual T decode(const Bytes &value) const = 0;
    transit_station_codec native() const {
        static_assert(alignof(T) <= alignof(std::max_align_t));
        static_assert(std::is_nothrow_destructible_v<T>);
        return {type_id(), version(), max_encoded_bytes(), sizeof(T), const_cast<Codec *>(this),
            [](void *context, const void *value, uint8_t *out, size_t capacity, size_t *written) {
                return callback([&] { const auto bytes = static_cast<Codec *>(context)->encode(*static_cast<const T *>(value));
                    if (bytes.size() > capacity) throw failure(TRANSIT_SDK_CODEC_ERROR, "encode-bound");
                    std::copy(bytes.begin(), bytes.end(), out); *written = bytes.size(); });
            },
            [](void *context, transit_sdk_bytes bytes, void *out) {
                return callback([&] { new(out) T(static_cast<Codec *>(context)->decode(copy_bytes(bytes))); });
            },
            [](void *, void *value) { static_cast<T *>(value)->~T(); }};
    }
};
template<class T> Bytes encode_cast(const T &value, const Codec<T> &codec, const char *native_directory = nullptr) {
    const auto encoding = codec.native(); transit_sdk_buffer out{}; check(transit_station_encode_cast(&value, &encoding, native_directory, &out)); return Buffer(out).copy();
}
enum class HttpMethod { Get = TRANSIT_HTTP_GET, Head = TRANSIT_HTTP_HEAD, Post = TRANSIT_HTTP_POST, Put = TRANSIT_HTTP_PUT, Patch = TRANSIT_HTTP_PATCH, Delete = TRANSIT_HTTP_DELETE, Options = TRANSIT_HTTP_OPTIONS };
struct HttpLiteral { std::string value; };
struct HttpVariable { std::string name, value; };
struct HttpSecretRef { std::string binding; uint64_t version; };
using HttpPiece = std::variant<HttpLiteral, HttpVariable, HttpSecretRef>;
struct HttpHeader { std::string name; std::vector<HttpPiece> value; };
struct HttpRequest { HttpMethod method; std::vector<HttpPiece> target; std::vector<HttpHeader> headers; };
struct HttpRequestOptions { uint64_t endpoint_revision, reconcile_before_ms; uint32_t max_attempts = 1; };
class PreparedHttpRequest {
    std::shared_ptr<transit_station_http_request> value_;
public:
    explicit PreparedHttpRequest(transit_station_http_request *value) : value_(value, transit_station_http_request_destroy) {
        if (!value) throw failure(TRANSIT_SDK_INVALID_ARGUMENT, "http-request");
    }
    const transit_station_http_request *native() const { return value_.get(); }
    transit_station_http_request_view info() const { transit_station_http_request_view out{}; check(transit_station_http_request_inspect(native(), &out)); return out; }
    Bytes reference() const { return copy_bytes(info().reference); }
    Bytes metadata() const { return copy_bytes(info().metadata); }
    Bytes body() const { return copy_bytes(info().body); }
};
inline std::vector<transit_station_http_piece> native_http_pieces(const std::vector<HttpPiece> &pieces) {
    if (pieces.size() > 128) throw failure(TRANSIT_SDK_INVALID_ARGUMENT, "http-pieces");
    const auto bytes = [](const std::string &value) { return transit_sdk_bytes{reinterpret_cast<const uint8_t *>(value.data()), value.size()}; };
    std::vector<transit_station_http_piece> out; out.reserve(pieces.size());
    for (const auto &piece : pieces) {
        transit_station_http_piece value{};
        std::visit([&](const auto &item) {
            using T = std::decay_t<decltype(item)>;
            if constexpr (std::is_same_v<T, HttpLiteral>) { value.kind = TRANSIT_HTTP_LITERAL; value.value = bytes(item.value); }
            else if constexpr (std::is_same_v<T, HttpVariable>) { value.kind = TRANSIT_HTTP_VARIABLE; value.name = bytes(item.name); value.value = bytes(item.value); }
            else { value.kind = TRANSIT_HTTP_SECRET; value.name = bytes(item.binding); value.version = item.version; }
        }, piece);
        out.push_back(value);
    }
    return out;
}
inline PreparedHttpRequest prepare_http(ResourceRef resource, uint64_t namespace_id, const HttpRequest &request,
    const Bytes &body, HttpRequestOptions options, const char *native_directory = nullptr) {
    if (request.headers.size() > 64) throw failure(TRANSIT_SDK_INVALID_ARGUMENT, "http-headers");
    const auto target = native_http_pieces(request.target);
    std::vector<std::vector<transit_station_http_piece>> fields; fields.reserve(request.headers.size());
    std::vector<transit_station_http_header> headers; headers.reserve(request.headers.size());
    for (const auto &header : request.headers) {
        fields.push_back(native_http_pieces(header.value));
        // Embedded NUL is never silently truncated by the C string boundary.
        checked_string(header.name);
        headers.push_back({header.name.c_str(), fields.back().data(), fields.back().size()});
    }
    const transit_station_http_template description{static_cast<transit_station_http_method>(request.method), target.data(), target.size(), headers.data(), headers.size()};
    const transit_station_http_options settings{resource.native(), namespace_id, options.endpoint_revision, options.reconcile_before_ms, options.max_attempts};
    transit_station_http_request *out = nullptr;
    check(transit_station_http_prepare(&description, bytes_view(body), &settings, native_directory, &out));
    return PreparedHttpRequest(out);
}
enum class ExchangeDiagnosticKind : uint32_t { CaptureFailure = TRANSIT_EXCHANGE_CAPTURE_FAILURE, NativeEffect = TRANSIT_EXCHANGE_NATIVE_EFFECT };
class HttpOutcome {
    transit_station_http_outcome value_{};
public:
    explicit HttpOutcome(transit_station_http_outcome value) : value_(value) {}
    const transit_station_http_outcome &native() const { return value_; }
    bool rejected() const { return value_.rejected; }
    transit_station_http_rejection rejection() const { if (!rejected()) throw failure(TRANSIT_SDK_INVALID_ARGUMENT, "http-not-rejected"); return value_.rejection; }
    std::string diagnostic() const { return std::string(value_.diagnostic.json, value_.diagnostic.size); }
    transit_station_http_phase phase() const { if (rejected()) throw failure(TRANSIT_SDK_INVALID_ARGUMENT, "http-rejected"); return value_.phase; }
    uint64_t exchange() const { return value_.exchange; }
    ResourceRef resource() const { return ResourceRef(value_.resource.realm, value_.resource.resource); }
    uint64_t effect() const { return value_.effect; }
    uint64_t attempt() const { return value_.attempt; }
    std::optional<uint16_t> status() const { return value_.status ? std::optional<uint16_t>(value_.status) : std::nullopt; }
    std::optional<Bytes> reference() const {
        if (value_.reference_size > sizeof(value_.reference)) throw failure(TRANSIT_SDK_INVALID_ARGUMENT, "http-reference");
        return value_.reference_size ? std::optional<Bytes>(Bytes(value_.reference, value_.reference + value_.reference_size)) : std::nullopt;
    }
};
inline HttpOutcome decode_http_reply(uint64_t realm, const Bytes &bytes, const char *native_directory = nullptr) {
    transit_station_http_outcome out{}; check(transit_station_http_decode(realm, bytes_view(bytes), native_directory, &out)); return HttpOutcome(out);
}
class HttpReleased {
    transit_station_http_released value_{};
public:
    explicit HttpReleased(transit_station_http_released value) : value_(value) {}
    ResourceRef resource() const { return ResourceRef(value_.resource.realm, value_.resource.resource); }
    uint64_t exchange() const { return value_.exchange; }
};
inline HttpReleased decode_http_released(uint64_t realm, const Bytes &bytes, const char *native_directory = nullptr) {
    transit_station_http_released out{}; check(transit_station_http_decode_released(realm, bytes_view(bytes), native_directory, &out)); return HttpReleased(out);
}
template<class T> using HttpMessage = std::variant<T, HttpOutcome, HttpReleased>;
template<class T> class HttpReplyCodec : public Codec<HttpMessage<T>> {
    std::shared_ptr<const Codec<T>> application_;
    uint64_t realm_;
    std::optional<std::string> directory_;
    std::string type_;
public:
    HttpReplyCodec(std::shared_ptr<const Codec<T>> application, uint64_t realm, std::optional<std::string> native_directory = {})
        : application_(std::move(application)), realm_(realm), directory_(std::move(native_directory)) {
        if (!application_) throw failure(TRANSIT_SDK_INVALID_ARGUMENT, "http-application-codec");
        type_ = "transit.http.reply+" + checked_string(application_->type_id());
        if (directory_) checked_string(*directory_);
    }
    const char *type_id() const noexcept override { return type_.c_str(); }
    uint32_t version() const noexcept override { return 1; }
    size_t max_encoded_bytes() const noexcept override { return std::max<size_t>(71, application_->max_encoded_bytes()); }
    Bytes encode(const HttpMessage<T> &message) const override {
        if (!std::holds_alternative<T>(message)) throw failure(TRANSIT_SDK_CODEC_ERROR, "receive-only-http-outcome");
        return application_->encode(std::get<T>(message));
    }
    HttpMessage<T> decode(const Bytes &bytes) const override {
        if (bytes.size() >= 4 && !std::memcmp(bytes.data(), "HTK1", 4))
            return decode_http_released(realm_, bytes, directory_ ? directory_->c_str() : nullptr);
        if (bytes.size() >= 4 && (!std::memcmp(bytes.data(), "HTR1", 4) || !std::memcmp(bytes.data(), "HTF1", 4)))
            return decode_http_reply(realm_, bytes, directory_ ? directory_->c_str() : nullptr);
        return application_->decode(bytes);
    }
};
enum class GrpcShape { Unary = TRANSIT_GRPC_UNARY, ServerStreaming = TRANSIT_GRPC_SERVER_STREAMING, ClientStreaming = TRANSIT_GRPC_CLIENT_STREAMING, Bidi = TRANSIT_GRPC_BIDI };
struct GrpcMethod { std::string path; GrpcShape shape; std::array<uint8_t,32> descriptor_digest; };
struct GrpcSecretRef { std::string binding; uint64_t version; };
using GrpcMetadataValue = std::variant<Bytes, GrpcSecretRef>;
struct GrpcMetadata { std::string name; GrpcMetadataValue value; };
struct GrpcRequest { GrpcMethod method; std::vector<GrpcMetadata> metadata; };
inline GrpcMethod grpc_method(const Bytes &descriptor, const std::string &path, const char *native_directory = nullptr) {
    checked_string(path); transit_station_grpc_method method{};
    check(transit_station_grpc_method_bind(bytes_view(descriptor), path.c_str(), native_directory, &method));
    GrpcMethod result{method.path, static_cast<GrpcShape>(method.shape), {}};
    std::copy(std::begin(method.descriptor_digest), std::end(method.descriptor_digest), result.descriptor_digest.begin());
    return result;
}
struct GrpcRequestOptions { uint64_t endpoint_revision, reconcile_before_ms; uint32_t max_attempts = 1; };
class PreparedGrpcRequest {
    std::shared_ptr<transit_station_grpc_request> value_;
public:
    explicit PreparedGrpcRequest(transit_station_grpc_request *value) : value_(value, transit_station_grpc_request_destroy) {
        if (!value) throw failure(TRANSIT_SDK_INVALID_ARGUMENT, "grpc-request");
    }
    const transit_station_grpc_request *native() const { return value_.get(); }
    transit_station_grpc_request_view info() const { transit_station_grpc_request_view out{}; check(transit_station_grpc_request_inspect(native(), &out)); return out; }
    Bytes reference() const { return copy_bytes(info().reference); }
    Bytes metadata() const { return copy_bytes(info().metadata); }
    Bytes batch() const { return copy_bytes(info().batch); }
};
inline PreparedGrpcRequest prepare_grpc(ResourceRef resource, uint64_t namespace_id, const GrpcRequest &request,
    const std::vector<Bytes> &messages, GrpcRequestOptions options, const char *native_directory = nullptr) {
    if (request.metadata.size() > 64 || messages.size() > 64) throw failure(TRANSIT_SDK_INVALID_ARGUMENT, "grpc-batch");
    transit_station_grpc_template description{};
    const auto &method = checked_string(request.method.path);
    if (method.size() > 512) throw failure(TRANSIT_SDK_INVALID_ARGUMENT, "grpc-method");
    std::copy(method.begin(),method.end(),description.method.path);
    description.method.shape = static_cast<transit_station_grpc_shape>(request.method.shape);
    std::copy(request.method.descriptor_digest.begin(),request.method.descriptor_digest.end(),description.method.descriptor_digest);
    std::vector<transit_station_grpc_metadata> fields; fields.reserve(request.metadata.size());
    for (const auto &entry : request.metadata) {
        checked_string(entry.name); transit_station_grpc_metadata field{}; field.name = entry.name.c_str();
        if (const auto *bytes = std::get_if<Bytes>(&entry.value)) field.bytes = bytes_view(*bytes);
        else { const auto &secret = std::get<GrpcSecretRef>(entry.value); checked_string(secret.binding); field.secret = true; field.binding = secret.binding.c_str(); field.version = secret.version; }
        fields.push_back(field);
    }
    description.metadata = fields.data(); description.metadata_count = fields.size();
    std::vector<transit_sdk_bytes> batch; batch.reserve(messages.size());
    for (const auto &message : messages) batch.push_back(bytes_view(message));
    const transit_station_grpc_options settings{resource.native(),namespace_id,options.endpoint_revision,options.reconcile_before_ms,options.max_attempts};
    transit_station_grpc_request *out = nullptr;
    check(transit_station_grpc_prepare(&description,batch.data(),batch.size(),&settings,native_directory,&out));
    return PreparedGrpcRequest(out);
}
class GrpcOutcome {
    transit_station_grpc_outcome value_{};
public:
    explicit GrpcOutcome(transit_station_grpc_outcome value) : value_(value) {}
    const transit_station_grpc_outcome &native() const { return value_; }
    bool rejected() const { return value_.rejected; }
    transit_station_grpc_rejection rejection() const { if (!rejected()) throw failure(TRANSIT_SDK_INVALID_ARGUMENT, "grpc-not-rejected"); return value_.rejection; }
    std::string diagnostic() const { return std::string(value_.diagnostic.json, value_.diagnostic.size); }
    transit_station_grpc_phase phase() const { if (rejected()) throw failure(TRANSIT_SDK_INVALID_ARGUMENT, "grpc-rejected"); return value_.phase; }
    uint64_t exchange() const { return value_.exchange; }
    ResourceRef resource() const { return ResourceRef(value_.resource.realm, value_.resource.resource); }
    uint64_t effect() const { return value_.effect; }
    uint64_t attempt() const { return value_.attempt; }
    std::optional<uint32_t> status() const { return value_.has_status ? std::optional<uint32_t>(value_.status) : std::nullopt; }
    std::optional<Bytes> reference() const {
        if (value_.reference_size > sizeof(value_.reference)) throw failure(TRANSIT_SDK_INVALID_ARGUMENT, "grpc-reference");
        return value_.reference_size ? std::optional<Bytes>(Bytes(value_.reference, value_.reference + value_.reference_size)) : std::nullopt;
    }
};
inline GrpcOutcome decode_grpc_reply(uint64_t realm, const Bytes &bytes, const char *native_directory = nullptr) {
    transit_station_grpc_outcome out{}; check(transit_station_grpc_decode(realm, bytes_view(bytes), native_directory, &out)); return GrpcOutcome(out);
}
class GrpcReleased {
    transit_station_grpc_released value_{};
public:
    explicit GrpcReleased(transit_station_grpc_released value) : value_(value) {}
    ResourceRef resource() const { return ResourceRef(value_.resource.realm, value_.resource.resource); }
    uint64_t exchange() const { return value_.exchange; }
};
inline GrpcReleased decode_grpc_released(uint64_t realm, const Bytes &bytes, const char *native_directory = nullptr) {
    transit_station_grpc_released out{}; check(transit_station_grpc_decode_released(realm, bytes_view(bytes), native_directory, &out)); return GrpcReleased(out);
}
template<class T> using GrpcMessage = std::variant<T, GrpcOutcome, GrpcReleased>;
template<class T> class GrpcReplyCodec : public Codec<GrpcMessage<T>> {
    std::shared_ptr<const Codec<T>> application_;
    uint64_t realm_;
    std::optional<std::string> directory_;
    std::string type_;
public:
    GrpcReplyCodec(std::shared_ptr<const Codec<T>> application, uint64_t realm, std::optional<std::string> native_directory = {})
        : application_(std::move(application)), realm_(realm), directory_(std::move(native_directory)) {
        if (!application_) throw failure(TRANSIT_SDK_INVALID_ARGUMENT, "grpc-application-codec");
        type_ = "transit.grpc.reply+" + checked_string(application_->type_id());
        if (directory_) checked_string(*directory_);
    }
    const char *type_id() const noexcept override { return type_.c_str(); }
    uint32_t version() const noexcept override { return 1; }
    size_t max_encoded_bytes() const noexcept override { return std::max<size_t>(73, application_->max_encoded_bytes()); }
    Bytes encode(const GrpcMessage<T> &message) const override {
        if (!std::holds_alternative<T>(message)) throw failure(TRANSIT_SDK_CODEC_ERROR, "receive-only-grpc-outcome");
        return application_->encode(std::get<T>(message));
    }
    GrpcMessage<T> decode(const Bytes &bytes) const override {
        if (bytes.size() >= 4 && !std::memcmp(bytes.data(), "GRK1", 4))
            return decode_grpc_released(realm_, bytes, directory_ ? directory_->c_str() : nullptr);
        if (bytes.size() >= 4 && (!std::memcmp(bytes.data(), "GRR1", 4) || !std::memcmp(bytes.data(), "GRF1", 4)))
            return decode_grpc_reply(realm_, bytes, directory_ ? directory_->c_str() : nullptr);
        return application_->decode(bytes);
    }
};

}
