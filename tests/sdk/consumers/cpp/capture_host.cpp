#include <transit/station.hpp>
#include <cassert>
#include <fstream>
using namespace transit::sdk;
using namespace transit::sdk::station;
namespace {
Bytes text(const std::string &value) { return Bytes(value.begin(), value.end()); }
Bytes read(const std::string &base, const char *suffix) {
    std::ifstream file(base + "." + suffix, std::ios::binary);
    assert(file);
    return Bytes(std::istreambuf_iterator<char>(file), {});
}
std::vector<Bytes> frames(const Bytes &bytes, size_t offset) {
    std::vector<Bytes> result;
    while (offset < bytes.size()) {
        assert(bytes.size() - offset >= 4);
        uint32_t length = 0;
        for (unsigned j = 0; j < 4; ++j)
            length |= uint32_t(bytes[offset++]) << (8 * j);
        assert(length <= bytes.size() - offset);
        result.emplace_back(bytes.begin() + offset, bytes.begin() + offset + length);
        offset += length;
    }
    return result;
}
CaptureDigest digest(const std::string &base, const char *suffix) {
    const auto data = read(base, suffix);
    assert(data.size() == 32);
    CaptureDigest d;
    std::copy(data.begin(), data.end(), d.begin());
    return d;
}
template <typename F> void rejected(F action) {
    bool refused = false;
    try {
        action();
    } catch (const Error &e) {
        assert(e.detail().kind != TRANSIT_SDK_UNKNOWN_OUTCOME);
        refused = true;
    }
    assert(refused);
}
} // namespace
int main(int argc, char **argv) {
    assert(argc == 8 || argc == 4);
    const std::string phase = argv[1], base = argv[3];
    const auto binding = Binding::restore(read(base, "binding"));
    const auto [connection, actor] = binding.caller();
    const bool replay = phase == "replay";
    const uint64_t principal = replay ? std::stoull(argv[7]) : actor;
    if (replay)
        assert(principal != actor);
    auto client = catalog::Client::open(
        ClientConfig::growing(argv[2]),
        Credential(connection.scope.resource.realm(), principal, base + (replay ? ".c-reader-seed" : ".seed")),
        connection);
    if (argc == 4) {
        std::vector<std::pair<Capture,transit_capture_preparation_failure>> failures;
        for (const auto &protocol : {std::string("http"), std::string("grpc")}) {
            const auto target = Capture::restore(read(base,(protocol+".capture").c_str()));
            if (phase == "refuse") {
                target.create(client);
                assert(!target.preparation_failure(client));
                auto request = CaptureRequest::restore(read(base,(protocol+".member").c_str()));
                for (int repeat=0;repeat<2;repeat++) {
                    try { request.prepare(client,0); assert(false); }
                    catch (const Error &e) {
                        assert(e.detail().kind==TRANSIT_SDK_REJECTED && std::string(e.detail().code)=="exchange.preparation_failed");
                        assert(e.detail().diagnostic.size && !e.detail().diagnostic_invalid);
                    }
                }
            }
            const auto failure = target.preparation_failure(client).value();
            assert(std::strstr(failure.diagnostic.json, protocol=="http" ? "InvalidHttpRequest" : "InvalidGrpcBatch"));
            failures.emplace_back(target,failure);
        }
        if (phase=="complete") {
            auto session=Behavior::bind(client,binding);
            Step step=Step::Recovering;
            for (int i=0;i<16 && step==Step::Recovering;++i)
                step=session.step([&](Turn &turn) {
                    for (const auto &entry: failures) {
                        auto actual=entry.first.complete_preparation(turn);
                        assert(!std::memcmp(actual.proposal.bytes,entry.second.proposal.bytes,32));
                        assert(!std::strcmp(actual.diagnostic.json,entry.second.diagnostic.json));
                    }
                    turn.put(text("handled"),text("not_dispatched"));
                });
            assert(step==Step::Committed);
        }
        return 0;
    }
    const auto original = Capture::restore(read(base, "c-declaration"));
    const auto type = read(base, "c-protocol");
    const bool http = type == text("http");
    assert(http || type == text("grpc"));
    const auto code = read(base, "status");
    const auto status = std::stoul(std::string(code.begin(), code.end()));
    if (phase == "attempts") {
        original.create(client);
        original.configure_attempts(client, 2);
        return 0;
    }
    if (phase == "followup") {
        const auto parent = CaptureRequest::restore(read(base, "c-parent-request"));
        const auto child = CaptureRequest::restore(read(base, "c-child-request"));
        const auto first = parent.followup(client, TRANSIT_CAPTURE_RETRY, child);
        const auto repeat = parent.followup(client, TRANSIT_CAPTURE_RETRY, child);
        assert(first.evidence.root == first.evidence.parent && first.evidence.child != first.evidence.root);
        assert(first.evidence.ordinal == 2 && repeat.evidence.ordinal == 2);
        assert(!first.root_input.empty() && first.root_input == repeat.root_input);
        return 0;
    }
    if (replay) {
        rejected([&] { original.replay(client, CaptureDigest{}); });
        auto reader = original.replay(client, digest(base, "c-chain"));
        const auto coverage = reader.coverage();
        std::vector<Bytes> expected = frames(read(base, "expected"), 0);
        Bytes all, body;
        for (const auto &m : expected)
            all.insert(all.end(), m.begin(), m.end());
        unsigned messages = 0;
        for (uint32_t i = 0; i < coverage.members; ++i) {
            const auto member = std::get<Replay::Member>(reader.read());
            assert(member.ordinal == i && member.protocol == (http ? TRANSIT_CAPTURE_HTTP : TRANSIT_CAPTURE_GRPC));
            if (member.kind == "response_body")
                body.insert(body.end(), member.data.begin(), member.data.end());
            if (member.kind == "response_message")
                ++messages;
        }
        const auto terminal = std::get<Replay::Completion>(reader.read());
        assert(body == all && messages == (http ? 0 : expected.size()) && terminal.status == status &&
               terminal.coverage.members == coverage.members);
        reader.close();
        return 0;
    }
    const bool prepare = phase == "prepare";
    assert(prepare || phase == "complete");
    if (prepare) {
        const auto route = read(base, "c-route");
        const auto resource = connection.scope.resource;
        original.create(client);
        auto save = [&](const auto &prepared) {
            assert(prepared.metadata() == read(base, "metadata"));
            rejected([&] { original.request(route, CaptureDigest{}, prepared).prepare(client, 0); });
            return CaptureRequest::restore(original.request(route, digest(base, "c-trust"), prepared).save());
        };
        const auto saved = [&] {
            const auto id = std::stoull(argv[4]), revision = std::stoull(argv[5]), deadline = std::stoull(argv[6]);
            if (http) {
                const auto body = read(base, "c-body");
                HttpRequest request{HttpMethod::Post, {HttpLiteral{"/committed"}},
                                    {{"Authorization", {HttpLiteral{"Bearer "}, HttpSecretRef{"peer", 1}}}}};
                auto prepared = prepare_http(resource, id, request, body, HttpRequestOptions{revision, deadline});
                assert(prepared.body() == body);
                return save(prepared);
            }
            const auto method = read(base, "c-method"), batch = read(base, "batch");
            const GrpcRequest request{
                {std::string(method.begin(), method.end()), GrpcShape::Unary, digest(base, "c-descriptor")},
                {{"authorization", GrpcSecretRef{"peer", 1}}, {"x-original-bin", Bytes{0, 255, 128}}}};
            auto prepared = prepare_grpc(resource, id, request, frames(batch, 8), GrpcRequestOptions{revision, deadline});
            assert(prepared.batch() == batch);
            return save(prepared);
        }();
        for (uint32_t i = 0;; ++i) {
            const auto member = saved.prepare(client, i), again = saved.prepare(client, i);
            assert(member.ordinal == i && again.ordinal == i && member.last == again.last &&
                   !std::memcmp(member.declaration.bytes, again.declaration.bytes, 32));
            if (member.last)
                break;
        }
    }
    auto session = Behavior::bind(client, binding);
    const auto handler = [&](Turn &turn) {
        if (prepare) {
            if (http)
                for (const auto *key : {"one", "two", "three", "four", "five"}) turn.put(text(key), Bytes(1024, 255));
            original.freeze_request(turn);
            const std::string text = "capture request";
            turn.journal({text.begin(), text.end()});
        } else {
            const auto outcome = original.complete_caller(turn);
            if (http) turn.put(text("http-result"), text("observed"));
            const auto chain = digest(base, "c-chain");
            assert(outcome.disposition == TRANSIT_CAPTURE_OBSERVED && outcome.effect && outcome.attempt &&
                   outcome.coverage.members && outcome.has_terminal && outcome.terminal_code == status + (http ? 0 : 1) &&
                   !std::memcmp(outcome.coverage.chain.bytes, chain.data(), 32));
        }
    };
    Step result = Step::Recovering;
    for (unsigned i = 0; i < 16 && result == Step::Recovering; ++i)
        result = session.step(handler);
    assert(result == Step::Committed);
}
