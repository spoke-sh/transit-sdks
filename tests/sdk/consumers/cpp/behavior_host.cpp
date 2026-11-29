#include <transit/station.hpp>
#include <cassert>
#include <fstream>
#include <thread>
#include <unistd.h>
using namespace transit::sdk;
using namespace transit::sdk::station;

int main(int argc, char **argv) {
    assert(argc == 5);
    const std::string schedule = argv[1];
    std::ifstream original(argv[4], std::ios::binary);
    Bytes bytes(std::istreambuf_iterator<char>(original), {});
    const auto binding = Binding::restore(Binding::restore(bytes).save());
    const auto [connection, principal] = binding.caller();
    auto client = catalog::Client::open(ClientConfig::growing(argv[2]),
                                        Credential(connection.scope.resource.realm(), principal, argv[3]), connection);
    auto session = Behavior::bind(client, binding);
    assert(!session.inspect().completed);
    Bytes expected(schedule == "large" ? 1024 : 128, 255);
    if (schedule != "large")
        for (size_t i = 0; i < expected.size(); ++i)
            expected[i] = static_cast<uint8_t>(i * 31 + 7);
    const Bytes value_key = {'v', 'a', 'l', 'u', 'e'};
    std::optional<Turn> retained;
    unsigned calls = 0;
    const auto handler = [&](Turn &turn) {
        assert(++calls == 1 && turn.input().kind == TRANSIT_STATION_CAST && turn.input().body == expected);
        retained = turn;
        std::thread detached([&] {
            bool busy = false;
            try {
                turn.put({'x'}, {'x'});
            } catch (const Error &e) {
                busy = e.detail().kind == TRANSIT_SDK_BUSY;
            }
            assert(busy);
        });
        detached.join();
        assert(!turn.get(value_key));
        turn.put(value_key, expected);
        if (schedule == "large")
            for (const std::string key : {"two", "three", "four", "five", "six"})
                turn.put({key.begin(), key.end()}, expected);
        assert(turn.get(value_key) == expected);
        if (schedule == "dispatch")
            _exit(86);
        const auto type = logical::Type::scalar(TRANSIT_LOGICAL_INT64);
        const auto atom = logical::Atom::signed_integer(42);
        const TableRow key{{logical::Field{"id", type, false, false}, logical::Cell::atom(atom)}};
        assert(!turn.read_table(key));
        turn.table("INSERT INTO " + binding.table_name() + " (id) VALUES ($1)", {std::make_pair(type, atom)});
        const auto row = turn.read_table(key);
        assert(row && row->size() == 1 && row->front().second.encode() == key.front().second.encode());
        if (schedule == "decision") {
            for (const uint8_t byte : {13, 14}) {
                DocumentId id;
                id.fill(byte);
                assert(!turn.document_head(id));
                transit_document_basis basis{};
                std::copy(id.begin(), id.end(), basis.document.bytes);
                basis.merge_epoch = 1;
                basis.byte_limit = 65536;
                Bytes text = {'h', 'a', 'n', 'd', 'l', 'e', 'd'}, field = {'s', 't', 'a', 't', 'u', 's'};
                transit_document_scalar value{};
                value.kind = TRANSIT_DOC_STRING;
                value.as.bytes = bytes_view(text);
                transit_document_edit edit{};
                edit.kind = TRANSIT_DOC_FIELD;
                edit.value = &value;
                edit.as.field = bytes_view(field);
                transit_document_causal change{};
                std::fill_n(change.replica.bytes, 16, 42);
                change.sequence = 1;
                change.edits = &edit;
                change.edit_count = 1;
                turn.change_document(basis, change);
                const auto head = turn.document_head(id);
                assert(head && !head->version().deleted && head->version().revision == 1);
                if (byte == 14) {
                    turn.delete_document(*head);
                    assert(turn.document_head(id)->version().deleted_revision == 2);
                }
            }
        }
        turn.journal({'h', 'a', 'n', 'd', 'l', 'e', 'd'});
        turn.emit(expected);
    };
    Step step = Step::Recovering;
    for (unsigned i = 0; i < 16 && step == Step::Recovering; ++i)
        step = session.step(handler);
    assert(step == Step::Committed && calls == 1 && session.inspect().completed == 1);
    if (schedule == "large") {
        const auto first = session.release_input(retained->input().claim_turn);
        assert(!first.empty() && first == session.release_input(retained->input().claim_turn));
    }
    bool expired = false;
    try {
        retained->put(value_key, expected);
    } catch (const Error &e) {
        expired = e.detail().kind == TRANSIT_SDK_TURN_EXPIRED;
    }
    assert(expired);
}
