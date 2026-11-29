#pragma once
#include <transit/behavior.hpp>
#include <transit/capture.h>
#include <transit/station_codecs.hpp>

namespace transit::sdk::station {
using CaptureDigest = std::array<uint8_t, 32>;
inline transit_capture_digest capture_digest(const CaptureDigest &d) {
    transit_capture_digest value;
    std::copy(d.begin(), d.end(), value.bytes);
    return value;
}
class Replay {
    std::unique_ptr<transit_station_replay, decltype(&transit_station_replay_destroy)> reader_;

  public:
    explicit Replay(transit_station_replay *p) : reader_(p, transit_station_replay_destroy) {}
    struct Member {
        std::string kind;
        transit_capture_protocol protocol;
        uint32_t ordinal;
        Bytes data;
    };
    struct Completion {
        transit_capture_protocol protocol;
        uint16_t status;
        transit_capture_coverage coverage;
    };
    using Event = std::variant<Member, Completion>;
    transit_capture_coverage coverage() const {
        transit_capture_coverage c{};
        check(transit_station_replay_coverage(reader_.get(), &c));
        return c;
    }
    Event read() {
        transit_replay_item value{};
        check(transit_station_replay_read(reader_.get(), &value));
        if (value.complete)
            return Completion{value.protocol, value.status, value.coverage};
        Buffer bytes(value.data);
        return Member{value.kind, value.protocol, value.ordinal, bytes.copy()};
    }
    void close() { check(transit_station_replay_close(reader_.get())); }
};
class CaptureRequest {
    std::shared_ptr<transit_station_capture_request> request_;

  public:
    explicit CaptureRequest(transit_station_capture_request *p)
        : request_(p, transit_station_capture_request_destroy) {}
    static CaptureRequest restore(const Bytes &saved) {
        transit_station_capture_request *p = nullptr;
        check(transit_station_capture_request_restore(bytes_view(saved), &p));
        return CaptureRequest(p);
    }
    Bytes save() const {
        transit_sdk_buffer b{};
        check(transit_station_capture_request_export(request_.get(), &b));
        return Buffer(b).copy();
    }
    struct Lineage {
        transit_capture_lineage evidence;
        Bytes root_input;
    };
    Lineage followup(catalog::Client &client, transit_capture_reason reason, const CaptureRequest &child) const {
        transit_capture_lineage evidence{};
        transit_sdk_buffer input{};
        check(transit_station_capture_followup(client.native(), request_.get(), reason, child.request_.get(), &evidence, &input));
        return {evidence, Buffer(input).copy()};
    }
    transit_capture_receipt prepare(catalog::Client &client, uint32_t ordinal) const {
        transit_capture_receipt receipt;
        check(transit_station_capture_prepare_member(client.native(), request_.get(), ordinal, &receipt));
        return receipt;
    }
};
class Capture {
    std::shared_ptr<transit_station_capture> original_;
    explicit Capture(transit_station_capture *p) : original_(p, transit_station_capture_destroy) {}

  public:
    static Capture restore(const Bytes &saved) {
        transit_station_capture *p = nullptr;
        check(transit_station_capture_restore(bytes_view(saved), &p));
        return Capture(p);
    }
    Bytes save() const {
        transit_sdk_buffer b{};
        check(transit_station_capture_export(original_.get(), &b));
        return Buffer(b).copy();
    }
    void configure_attempts(catalog::Client &client, uint32_t limit) const {
        check(transit_station_capture_attempts(client.native(), original_.get(), limit));
    }
    void create(catalog::Client &client) const {
        check(transit_station_capture_create(client.native(), original_.get()));
    }
    void abandon(catalog::Client &client) const {
        check(transit_station_capture_abandon(client.native(), original_.get()));
    }
    void retire(catalog::Client &client) const {
        check(transit_station_capture_retire(client.native(), original_.get()));
    }
    CaptureRequest request(const Bytes &route, const std::optional<CaptureDigest> &trust,
                           const PreparedHttpRequest &prepared) const {
        const auto digest = trust ? capture_digest(*trust) : transit_capture_digest{};
        transit_station_capture_request *p = nullptr;
        check(transit_station_capture_http(original_.get(), bytes_view(route), trust ? &digest : nullptr,
                                           prepared.native(), &p));
        return CaptureRequest(p);
    }
    CaptureRequest request(const Bytes &route, const std::optional<CaptureDigest> &trust,
                           const PreparedGrpcRequest &prepared) const {
        const auto digest = trust ? capture_digest(*trust) : transit_capture_digest{};
        transit_station_capture_request *p = nullptr;
        check(transit_station_capture_grpc(original_.get(), bytes_view(route), trust ? &digest : nullptr,
                                           prepared.native(), &p));
        return CaptureRequest(p);
    }
    void freeze_request(Turn &turn) const {
        check(transit_station_turn_freeze_request(turn.native(), original_.get()));
    }
    std::optional<transit_capture_preparation_failure> preparation_failure(catalog::Client &client) const {
        bool found = false;
        transit_capture_preparation_failure failure{};
        check(transit_station_capture_preparation_failure(client.native(), original_.get(), &found, &failure));
        if (found) return failure;
        return std::nullopt;
    }
    transit_capture_preparation_failure complete_preparation(Turn &turn) const {
        transit_capture_preparation_failure failure{};
        check(transit_station_turn_complete_preparation(turn.native(), original_.get(), &failure));
        return failure;
    }
    transit_capture_outcome complete_caller(Turn &turn) const {
        transit_capture_outcome outcome{};
        check(transit_station_turn_complete_caller(turn.native(), original_.get(), &outcome));
        return outcome;
    }
    Replay replay(catalog::Client &client, const CaptureDigest &chain,
                  transit_capture_policy policy = TRANSIT_CAPTURE_RECORDED) const {
        transit_station_replay *p = nullptr;
        check(transit_station_replay_open(client.native(), original_.get(), capture_digest(chain), policy, &p));
        return Replay(p);
    }
};
} // namespace transit::sdk::station
