#include <transit/sdk_examples.hpp>
#include <fstream>
#include <iostream>
#include <charconv>
using namespace transit::sdk;
using namespace transit::sdk::station;
using namespace transit::sdk::examples;

static Binding binding(const char *path) {
    std::ifstream file(path, std::ios::binary);
    if (!file)
        throw std::runtime_error("Couldn't open the saved binding");
    Bytes data(65537);
    file.read(reinterpret_cast<char *>(data.data()), data.size());
    if (file.bad() || file.gcount() == static_cast<std::streamsize>(data.size()))
        throw std::runtime_error("Invalid binding size");
    data.resize(static_cast<size_t>(file.gcount()));
    return Binding::restore(data);
}
int main(int argc, char **argv) try {
    if (argc != 7) {
        std::cerr << "Usage: transit-cpp-counter URL service|requester|table SEED_FILE BINDING PEER_BINDING COMMITS\n";
        return 2;
    }
    auto actor = binding(argv[4]), peer = binding(argv[5]);
    auto [connection, principal] = actor.caller();
    const std::string count = argv[6];
    uint64_t remaining = 0;
    auto parsed = std::from_chars(count.data(), count.data() + count.size(), remaining);
    if (parsed.ec != std::errc{} || parsed.ptr != count.data() + count.size())
        return 2;
    auto client = catalog::Client::open(ClientConfig::growing(argv[1]),
                                        Credential(connection.scope.resource.realm(), principal, argv[3]), connection);
    auto behavior = Behavior::bind(client, actor);
    const std::string role = argv[2];
    std::function<void(Turn &)> handler;
    if (role == "service")
        handler = [h = Counter(peer)](Turn &turn) { h.handle(turn); };
    else if (role == "requester")
        handler = [h = Requester(peer)](Turn &turn) { h.handle(turn); };
    else if (role == "table")
        handler = [h = TableService(actor)](Turn &turn) { h.handle(turn); };
    else
        return 2;
    behavior.bootstrap();
    std::optional<uint64_t> claim;
    while (remaining) {
        const auto result = behavior.step(
            [&](Turn &turn) {
                claim = turn.input().claim_turn;
                handler(turn);
            },
            FailurePolicy::Stop);
        if (result == Step::Recovering)
            continue;
        if (result != Step::Committed)
            throw std::runtime_error("Expected a committed Queue input");
        if (claim) {
            behavior.release_input(*claim);
            claim.reset();
        }
        --remaining;
    }
    return 0;
} catch (const std::exception &e) {
    std::cerr << e.what() << '\n';
    return 1;
}
