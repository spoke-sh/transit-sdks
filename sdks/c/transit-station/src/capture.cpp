#include <transit/capture.h>
#include "document_change.hpp"
using namespace transit::sdk::catalog_detail;
namespace sd = transit::sdk::station_detail;
namespace ld = transit::sdk::logical_detail;

struct transit_station_capture {
    Json declaration;
};
struct transit_station_capture_request {
    Json original;
};
struct transit_station_replay {
    transit_station_catalog_client *client;
    Json scope;
    transit_capture_protocol protocol;
    transit_capture_coverage coverage{};
    uint32_t next = 0;
    uint64_t bytes = 0;
    bool closed = false, poisoned = false, completed = false;
    std::mutex mutex;
    explicit transit_station_replay(transit_station_catalog_client *c) : client(c) { retain_catalog(c); }
    ~transit_station_replay() { release_catalog(client); }
    Json call(Json action) { return station_action(client, StationSurface::replay, action, false); }
    void close() {
        if (closed || scope.is_null())
            return;
        call(tag("close", scope)).fields({"closed"});
        closed = true;
    }
};
namespace {
transit_capture_digest digest(const Json &value) {
    transit_capture_digest result{};
    const auto &s = value.string();
    require(s.size() == 64, "capture-digest");
    const auto data = unhex(s, 32);
    require(hex(data) == s, "capture-digest");
    std::copy(data.begin(), data.end(), result.bytes);
    return result;
}
Json digest_wire(transit_capture_digest value) {
    return Json::string(hex(Bytes(std::begin(value.bytes), std::end(value.bytes))));
}
transit_capture_protocol protocol(const Json &original) {
    const auto id = original.at("protocol").number(2, false);
    return id == 1 ? TRANSIT_CAPTURE_HTTP : TRANSIT_CAPTURE_GRPC;
}
void check_declaration(const Json &v) {
    validate("CaptureAction", tag("create", v));
    current(v.at("definition"));
    (void)protocol(v);
    for (const char *key : {"id", "namespace", "pid", "deadline_ms"})
        (void)ld::wide(v.at(key), false);
    (void)digest(v.at("endpoint"));
    (void)digest(v.at("policy"));
    const auto &limits = v.at("limits");
    (void)limits.at("segments").number(UINT32_MAX, false);
    (void)limits.at("segment_bytes").number(UINT32_MAX, false);
    (void)ld::wide(limits.at("capture_bytes"), false);
}
transit_capture_coverage coverage(const Json &v) {
    return {static_cast<uint32_t>(v.at("members").number(UINT32_MAX)), ld::wide(v.at("bytes")), digest(v.at("chain"))};
}
transit_capture_preparation_failure preparation_failure(const Json &value, const Json &original) {
    const auto &input = value.at("input"), &diagnostic = value.at("diagnostic");
    const auto &id = diagnostic.at("identity");
    require(diagnostic.at("code").string() == "exchange.preparation_failed" &&
            diagnostic.at("stage").string() == "prepare" && diagnostic.at("outcome").string() == "not_applicable" &&
            diagnostic.at("evidence").string() == "domain_status" && id.at("domain").string() == "exchange" &&
            equal(id.at("id"), original.at("id")) && equal(input, original.at("input")), "capture-preparation-evidence");
    transit_capture_preparation_failure out{};
    out.declaration = digest(value.at("declaration"));
    out.proposal = digest(value.at("proposal"));
    out.queue = sd::read_partition(input.at("target"));
    out.operation = sd::read_operation(input.at("operation"));
    out.ordinal = static_cast<uint32_t>(input.at("ordinal").number(UINT32_MAX));
    const auto bytes = ld::encode(diagnostic, sizeof(out.diagnostic.json) - 1);
    std::copy(bytes.begin(), bytes.end(), out.diagnostic.json);
    out.diagnostic.size = bytes.size();
    return out;
}
void control(transit_station_catalog_client *client, const transit_station_capture *capture, const char *name) {
    require(capture, "capture-original");
    const auto result = station_action(client, StationSurface::capture, tag(name, capture->declaration), true);
    if (result.variant().first != "done")
        fail(TRANSIT_SDK_UNKNOWN_OUTCOME, "capture-control-receipt");
}
void export_value(const Json &value, size_t limit, transit_sdk_buffer *out) {
    *out = owned(sd::json(ld::encode(value, limit)));
}
void check_request(const Json &request) {
    const auto &capture = request.at("capture");
    check_declaration(capture);
    validate("CaptureAction", tag("prepare", request));
    if (!request.at("trust_digest").is_null())
        (void)digest(request.at("trust_digest"));
    const auto &[kind, body] = request.at("request").variant();
    require(kind == (protocol(capture) == TRANSIT_CAPTURE_HTTP ? "http" : "grpc") &&
                body.at("route").at("endpoint").at("ca_file").is_null(),
            "capture-route");
}
std::unique_ptr<transit_station_capture_request> prepare(const transit_station_capture *capture,
                                                         transit_sdk_bytes route, const transit_capture_digest *trust,
                                                         const char *protocol_name, transit_sdk_bytes metadata,
                                                         transit_sdk_bytes data) {
    require(capture && metadata.size && metadata.size <= 8192, "capture-request");
    const bool http = std::string_view(protocol_name) == "http";
    auto request = std::make_unique<transit_station_capture_request>();
    const auto body = Json::object({{"route", ld::parse(route, 65536)},
                                    {"metadata", sd::binary_value(metadata, 8192)},
                                    {http ? "body" : "batch", sd::binary_value(data, http ? 65536 : 65544)}});
    request->original = Json::object({{"capture", capture->declaration},
                                      {"ordinal", Json::integer(0)},
                                      {"trust_digest", trust ? digest_wire(*trust) : Json{}},
                                      {"request", tag(protocol_name, body)}});
    check_request(request->original);
    return request;
}
template <size_t N> void label(const Json &value, char (&out)[N]) {
    const auto &s = value.string();
    require(!s.empty() && s.size() < N && s.find('\0') == std::string::npos, "capture-label");
    std::copy(s.begin(), s.end(), out);
    out[s.size()] = 0;
}
} // namespace
extern "C" {
transit_sdk_error transit_station_capture_restore(transit_sdk_bytes saved, transit_station_capture **out) {
    if (out)
        *out = nullptr;
    return boundary([&] {
        require(out, "capture-restore");
        auto c = std::make_unique<transit_station_capture>();
        c->declaration = ld::parse(saved, 16384);
        check_declaration(c->declaration);
        *out = c.release();
    });
}
transit_sdk_error transit_station_capture_export(const transit_station_capture *capture, transit_sdk_buffer *out) {
    if (out)
        *out = {};
    return boundary([&] {
        require(capture && out, "capture-export");
        export_value(capture->declaration, 16384, out);
    });
}
void transit_station_capture_destroy(transit_station_capture *capture) { delete capture; }
transit_sdk_error transit_station_capture_create(transit_station_catalog_client *c, const transit_station_capture *v) {
    return boundary([&] { control(c, v, "create"); });
}
transit_sdk_error transit_station_capture_attempts(transit_station_catalog_client *client, const transit_station_capture *capture, uint32_t limit) {
    return boundary([&] {
        require(capture && limit, "capture-attempts");
        const auto result = station_action(client, StationSurface::capture,
            tag("attempts", Json::object({{"capture", capture->declaration}, {"limit", Json::integer(limit)}})), true);
        if (result.variant().first != "done") fail(TRANSIT_SDK_UNKNOWN_OUTCOME, "capture-budget-receipt");
    });
}
transit_sdk_error transit_station_capture_followup(transit_station_catalog_client *client, const transit_station_capture_request *parent,
                                                   transit_capture_reason reason, const transit_station_capture_request *child,
                                                   transit_capture_lineage *out, transit_sdk_buffer *root_input) {
    if (out) *out = {};
    if (root_input) *root_input = {};
    return boundary([&] {
        require(parent && child && out && root_input, "capture-followup");
        const auto &before = parent->original.at("capture");
        const auto &after = child->original.at("capture");
        const auto kind = protocol(before);
        const char *label;
        switch (reason) {
        case TRANSIT_CAPTURE_RETRY: label = "retry"; break;
        case TRANSIT_CAPTURE_REDIRECT: label = "redirect"; break;
        case TRANSIT_CAPTURE_RECONCILE: label = "reconcile"; break;
        case TRANSIT_CAPTURE_CANCEL: label = "cancel"; break;
        default: fail(TRANSIT_SDK_INVALID_ARGUMENT, "capture-reason");
        }
        require(protocol(after) == kind && (kind == TRANSIT_CAPTURE_HTTP || reason == TRANSIT_CAPTURE_RETRY), "capture-followup");
        Json route{};
        if (kind == TRANSIT_CAPTURE_HTTP) route = parent->original.at("request").at("http").at("route");
        const auto action = tag("followup", Json::object({{"parent", before}, {"reason", Json::string(label)},
                                                         {"parent_http_route", route}, {"first", child->original}}));
        const auto result = station_action(client, StationSurface::capture, action, true);
        try {
            const auto &link = result.at("lineage");
            const auto &decision = link.at("decision");
            const auto ordinal = link.at("ordinal").number(UINT32_MAX);
            require(ordinal >= 2 && link.at("parent").string() == before.at("id").string() &&
                    link.at("child").string() == after.at("id").string() && decision.at("reason").string() == label, "capture-lineage");
            const transit_capture_lineage receipt{ld::wide(link.at("root"), false), ld::wide(link.at("parent"), false),
                ld::wide(link.at("child"), false), ld::wide(decision.at("policy"), false), ld::wide(decision.at("revision"), false),
                static_cast<uint32_t>(ordinal), reason, digest(link.at("root_digest")), digest(link.at("parent_digest")),
                digest(link.at("child_digest")), digest(decision.at("context"))};
            export_value(link.at("root_input"), 8192, root_input);
            *out = receipt;
        } catch (...) {
            fail(TRANSIT_SDK_UNKNOWN_OUTCOME, "capture-lineage-receipt");
        }
    });
}
transit_sdk_error transit_station_capture_abandon(transit_station_catalog_client *c, const transit_station_capture *v) {
    return boundary([&] { control(c, v, "abandon"); });
}
transit_sdk_error transit_station_capture_retire(transit_station_catalog_client *c, const transit_station_capture *v) {
    return boundary([&] { control(c, v, "retire"); });
}
transit_sdk_error transit_station_capture_http(const transit_station_capture *capture, transit_sdk_bytes route,
                                               const transit_capture_digest *trust,
                                               const transit_station_http_request *prepared,
                                               transit_station_capture_request **out) {
    if (out)
        *out = nullptr;
    return boundary([&] {
        require(out, "capture-http");
        transit_station_http_request_view v{};
        const auto result = transit_station_http_request_inspect(prepared, &v);
        if (result.kind != TRANSIT_SDK_OK)
            throw Failure{result};
        *out = prepare(capture, route, trust, "http", v.metadata, v.body).release();
    });
}
transit_sdk_error transit_station_capture_grpc(const transit_station_capture *capture, transit_sdk_bytes route,
                                               const transit_capture_digest *trust,
                                               const transit_station_grpc_request *prepared,
                                               transit_station_capture_request **out) {
    if (out)
        *out = nullptr;
    return boundary([&] {
        require(out, "capture-grpc");
        transit_station_grpc_request_view v{};
        const auto result = transit_station_grpc_request_inspect(prepared, &v);
        if (result.kind != TRANSIT_SDK_OK)
            throw Failure{result};
        *out = prepare(capture, route, trust, "grpc", v.metadata, v.batch).release();
    });
}
transit_sdk_error transit_station_capture_request_export(const transit_station_capture_request *request,
                                                         transit_sdk_buffer *out) {
    if (out)
        *out = {};
    return boundary([&] {
        require(request && out, "capture-request-export");
        export_value(request->original, max_action, out);
    });
}
transit_sdk_error transit_station_capture_request_restore(transit_sdk_bytes saved,
                                                          transit_station_capture_request **out) {
    if (out)
        *out = nullptr;
    return boundary([&] {
        require(out, "capture-request-restore");
        auto request = std::make_unique<transit_station_capture_request>();
        request->original = ld::parse(saved, max_action);
        check_request(request->original);
        require(request->original.at("ordinal").number(UINT32_MAX) == 0, "capture-request-ordinal");
        *out = request.release();
    });
}
void transit_station_capture_request_destroy(transit_station_capture_request *request) { delete request; }
transit_sdk_error transit_station_capture_preparation_failure(transit_station_catalog_client *client,
                                                         const transit_station_capture *capture, bool *found,
                                                         transit_capture_preparation_failure *out) {
    if (found) *found = false;
    if (out) *out = {};
    return boundary([&] {
        require(capture && found && out, "capture-preparation");
        const auto result = station_action(client, StationSurface::capture, tag("preparation_failure", capture->declaration), false);
        const auto &value = result.at("preparation_failure");
        if (!value.is_null()) {
            *out = preparation_failure(value, capture->declaration);
            *found = true;
        }
    });
}

transit_sdk_error transit_station_turn_complete_preparation(transit_station_turn *turn, const transit_station_capture *capture,
                                                         transit_capture_preparation_failure *out) {
    if (out) *out = {};
    return boundary([&] {
        require(capture && out, "capture-complete-preparation");
        const auto result = sd::apply_work(turn, tag("complete_preparation", capture->declaration));
        *out = preparation_failure(result.at("not_dispatched"), capture->declaration);
    });
}

transit_sdk_error transit_station_capture_prepare_member(transit_station_catalog_client *client,
                                                         const transit_station_capture_request *request,
                                                         uint32_t ordinal, transit_capture_receipt *out) {
    if (out)
        *out = {};
    return boundary([&] {
        require(request && out, "capture-prepare");
        const auto &original = request->original;
        require(ordinal < original.at("capture").at("limits").at("segments").number(UINT32_MAX, false),
                "capture-member");
        const auto action = tag("prepare", Json::object({{"capture", original.at("capture")},
                                                         {"request", original.at("request")},
                                                         {"trust_digest", original.at("trust_digest")},
                                                         {"ordinal", Json::integer(ordinal)}}));
        const auto result = station_action(client, StationSurface::capture, action, true);
        if (result.variant().first == "preparation_failure") {
            auto refusal = sd::error(TRANSIT_SDK_REJECTED, "prepare");
            try {
                refusal.diagnostic = preparation_failure(result.at("preparation_failure"), original.at("capture")).diagnostic;
                std::strcpy(refusal.code, "exchange.preparation_failed");
            } catch (...) {
                fail(TRANSIT_SDK_UNKNOWN_OUTCOME, "capture-preparation-receipt");
            }
            throw sd::Failure{refusal};
        }
        try {
            const auto &v = result.at("prepared");
            require(v.at("ordinal").number(UINT32_MAX) == ordinal, "capture-receipt");
            *out = {digest(v.at("declaration")), ordinal, v.at("last").boolean()};
        } catch (...) {
            fail(TRANSIT_SDK_UNKNOWN_OUTCOME, "capture-member-receipt");
        }
    });
}
transit_sdk_error transit_station_turn_freeze_request(transit_station_turn *turn,
                                                      const transit_station_capture *capture) {
    return boundary([&] {
        require(capture, "capture-freeze");
        sd::apply_work(turn, tag("freeze_request", capture->declaration)).fields({"done"});
    });
}
transit_sdk_error transit_station_turn_complete_caller(transit_station_turn *turn,
                                                       const transit_station_capture *capture,
                                                       transit_capture_outcome *out) {
    if (out)
        *out = {};
    return boundary([&] {
        require(capture && out, "capture-complete");
        const auto result = sd::apply_work(turn, tag("complete_caller", capture->declaration));
        const auto &v = result.at("outcome");
        transit_capture_outcome value{};
        value.declaration = digest(v.at("capture"));
        value.coverage = coverage(v.at("coverage"));
        if (!v.at("effect").is_null())
            value.effect = ld::wide(v.at("effect"), false);
        if (!v.at("attempt").is_null())
            value.attempt = ld::wide(v.at("attempt"), false);
        const auto &disposition = v.at("disposition").string();
        if (disposition == "observed")
            value.disposition = TRANSIT_CAPTURE_OBSERVED;
        else if (disposition == "not_dispatched")
            value.disposition = TRANSIT_CAPTURE_NOT_DISPATCHED;
        else if (disposition == "closed_unknown")
            value.disposition = TRANSIT_CAPTURE_CLOSED_UNKNOWN;
        else if (disposition == "cancelled")
            value.disposition = TRANSIT_CAPTURE_CANCELLED;
        else if (disposition == "abandoned")
            value.disposition = TRANSIT_CAPTURE_ABANDONED;
        else
            fail(TRANSIT_SDK_INCOMPATIBLE_NATIVE, "capture-disposition");
        const auto &terminal = v.at("terminal");
        value.has_terminal = !terminal.is_null();
        if (value.has_terminal) {
            value.terminal_ordinal = static_cast<uint32_t>(terminal.at("ordinal").number(UINT32_MAX));
            value.terminal_kind = static_cast<uint32_t>(terminal.at("kind").number(UINT32_MAX, false));
            value.terminal_code = static_cast<uint32_t>(terminal.at("code").number(UINT32_MAX, false));
            require(uint64_t(value.terminal_ordinal) + 1 == value.coverage.members, "capture-terminal-coverage");
        }
        require(value.disposition != TRANSIT_CAPTURE_OBSERVED || (value.effect && value.attempt && value.has_terminal),
                "capture-observation");
        const auto &failure = v.at("failure");
        value.has_failure = !failure.is_null();
        if (value.has_failure) {
            label(failure.at("cause").at("reason"), value.failure_reason);
            value.failure_prefix = coverage(failure.at("prefix"));
        }
        *out = value;
    });
}
transit_sdk_error transit_station_replay_open(transit_station_catalog_client *client,
                                              const transit_station_capture *capture, transit_capture_digest chain,
                                              transit_capture_policy policy, transit_station_replay **out) {
    if (out)
        *out = nullptr;
    return boundary([&] {
        require(client && capture && out &&
                    (policy == TRANSIT_CAPTURE_RECORDED || policy == TRANSIT_CAPTURE_REQUIRE_UNREDACTED),
                "replay-open");
        auto reader = std::make_unique<transit_station_replay>(client);
        reader->protocol = protocol(capture->declaration);
        const auto result = reader->call(tag(
            "open",
            Json::object(
                {{"capture", capture->declaration},
                 {"chain", digest_wire(chain)},
                 {"policy", Json::string(policy == TRANSIT_CAPTURE_RECORDED ? "captured" : "require_unredacted")}})));
        const auto &v = result.at("opened");
        reader->scope = v.at("scope");
        (void)ld::wide(reader->scope, false);
        try {
            reader->coverage = coverage(v.at("coverage"));
            require(!std::memcmp(chain.bytes, reader->coverage.chain.bytes, 32), "replay-chain");
        } catch (...) {
            reader->close();
            throw;
        }
        *out = reader.release();
    });
}
transit_sdk_error transit_station_replay_coverage(const transit_station_replay *reader, transit_capture_coverage *out) {
    return boundary([&] {
        require(reader && out, "replay-coverage");
        *out = reader->coverage;
    });
}
transit_sdk_error transit_station_replay_read(transit_station_replay *reader, transit_replay_item *out) {
    if (out)
        *out = {};
    return boundary([&] {
        require(reader && out, "replay-read");
        std::lock_guard guard(reader->mutex);
        if (reader->closed || reader->poisoned || reader->completed)
            fail(TRANSIT_SDK_CLOSED, "replay-reader");
        try {
            const auto result = reader->call(tag("next", reader->scope));
            transit_replay_item item{};
            item.protocol = reader->protocol;
            const std::string_view protocol_name = item.protocol == TRANSIT_CAPTURE_HTTP ? "http" : "grpc";
            const auto &[kind, v] = result.variant();
            if (kind == "member") {
                const auto &[protocol_tag, member_kind] = v.at("kind").variant();
                require(protocol_tag == protocol_name && reader->next < reader->coverage.members &&
                            v.at("ordinal").number(UINT32_MAX) == reader->next,
                        "replay-ordinal");
                const auto bytes = sd::read_binary_value(v.at("bytes"));
                require(bytes.size() <= 16384 && bytes.size() <= reader->coverage.bytes - reader->bytes,
                        "replay-member-bytes");
                item.ordinal = reader->next;
                label(member_kind, item.kind);
                item.data = owned(bytes);
                ++reader->next;
                reader->bytes += bytes.size();
            } else {
                require(kind == "complete", "replay-terminal");
                item.coverage = coverage(v.at("coverage"));
                const auto &[protocol_tag, terminal] = v.at("terminal").variant();
                require(protocol_tag == protocol_name && item.coverage.members == reader->next &&
                            reader->next == reader->coverage.members && item.coverage.bytes == reader->bytes &&
                            reader->bytes == reader->coverage.bytes &&
                            !std::memcmp(item.coverage.chain.bytes, reader->coverage.chain.bytes, 32),
                        "replay-completion");
                item.status = static_cast<uint16_t>(
                    terminal.at("status").number(item.protocol == TRANSIT_CAPTURE_HTTP ? 599 : 16));
                require(item.protocol != TRANSIT_CAPTURE_HTTP || item.status >= 200, "replay-http-status");
                item.complete = true;
                reader->completed = true;
            }
            *out = item;
        } catch (...) {
            reader->poisoned = true;
            throw;
        }
    });
}
transit_sdk_error transit_station_replay_close(transit_station_replay *reader) {
    return boundary([&] {
        require(reader, "replay-close");
        std::lock_guard guard(reader->mutex);
        reader->close();
    });
}
void transit_station_replay_destroy(transit_station_replay *reader) {
    if (reader) {
        (void)transit_station_replay_close(reader);
        delete reader;
    }
}
}
