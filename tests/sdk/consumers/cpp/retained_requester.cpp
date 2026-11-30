#include "retained_io.h"
#include <transit/retained.hpp>
using namespace transit::sdk;
namespace results = transit::sdk::station::retained;
int main(int argc, char **argv) {
    assert(argc == 12 || argc == 15 || argc == 18 || argc == 21 || argc == 24);
    const auto realm = number(argv[5]);
    station::catalog::Connection connection{
        {ResourceRef(realm, number(argv[7])), number(argv[8])}, number(argv[9]), number(argv[10]), {}};
    if (strcmp(argv[11], "-"))
        connection.role = number(argv[11]);
    auto client = results::Client::open(ClientConfig::growing(argv[2]), Credential(realm, number(argv[6]), argv[4]),
                                        connection, argv[3]);
    const auto input = read_saved(".", "input");
    Bytes original(input.data, input.data + input.size);
    free(const_cast<uint8_t *>(input.data));
    if (!strcmp(argv[1], "send")) {
        const auto result = client.send(original);
        if (const auto *page = std::get_if<results::Page>(&result))
            report_page(page->cursor, bytes_view(page->arrow), page->rows,
                        page->commitments ? page->commitments->at(0).data() : nullptr,
                        page->commitments ? page->commitments->at(1).data() : nullptr);
        else
            printf("{\"phase\":\"%s\"}\n",
                   phase_name(static_cast<transit_retained_outcome>(std::get<results::Phase>(result))));
    } else {
        results::Reference ref{std::move(original), number(argv[12]), number(argv[13]), number(argv[14]),
                               results::Source::Table};
        Bytes signed_work;
        if (!strcmp(argv[1], "cancel")) {
            signed_work = client.prepare_cancel(ref);
        } else if (argc == 18 || argc == 24) {
            results::Reference second{ref.slot, number(argv[argc-3]), number(argv[argc-2]), number(argv[argc-1]), results::Source::KeyValue};
            signed_work = !strcmp(argv[1], "status") ? client.prepare_status(ref, &second) : client.prepare_read_pair(ref, second, cursor_args(argc, argv));
        } else {
            signed_work = !strcmp(argv[1], "status") ? client.prepare_status(ref) : client.prepare_read(ref, cursor_args(argc, argv));
        }
        assert(fwrite(signed_work.data(), 1, signed_work.size(), stdout) == signed_work.size());
    }
}
