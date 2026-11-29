#pragma once
#include <transit/catalog.hpp>
#include <transit/retained.h>

namespace transit::sdk::station::retained {
using Cursor = transit_retained_cursor;
enum class Source {
    Table = TRANSIT_RETAINED_TABLE,
    KeyValue = TRANSIT_RETAINED_KV,
    Document = TRANSIT_RETAINED_DOCUMENT
};
struct Reference {
    Bytes slot;
    uint64_t database, schema, object;
    Source source;
    transit_retained_reference native() const {
        return {bytes_view(slot), database, schema, object, static_cast<transit_retained_kind>(source)};
    }
};
struct Page {
    Cursor cursor;
    Bytes arrow;
    uint8_t rows;
};
enum class Phase { Complete, Cancelled };
using Result = std::variant<Page, Phase>;

class Client {
    std::unique_ptr<transit_retained_client, decltype(&transit_retained_destroy)> client_;
    explicit Client(transit_retained_client *client) : client_(client, transit_retained_destroy) {}

  public:
    static Client open(const ClientConfig &config, const Credential &credential, const catalog::Connection &connection,
                       const std::string &result_url) {
        const auto settings = config.native();
        const auto identity = credential.native();
        transit_retained_client *client = nullptr;
        check(transit_retained_open(&settings, &identity, catalog::detail::native(connection),
                                    catalog::detail::text(result_url), &client));
        return Client(client);
    }
    Bytes prepare_read(const Reference &ref, const Cursor &cursor = {}) const {
        const auto native = ref.native();
        transit_sdk_buffer signed_work{};
        check(transit_retained_prepare_read(client_.get(), &native, &cursor, &signed_work));
        return Buffer(signed_work).copy();
    }
    Bytes prepare_read_pair(const Reference &first, const Reference &second, const Cursor &cursor = {}) const {
        const auto a = first.native(), b = second.native();
        transit_sdk_buffer work{};
        check(transit_retained_prepare_read_pair(client_.get(), &a, &b, &cursor, &work));
        return Buffer(work).copy();
    }
    Bytes prepare_cancel(const Reference &ref) const {
        const auto native = ref.native();
        transit_sdk_buffer signed_work{};
        check(transit_retained_prepare_cancel(client_.get(), &native, &signed_work));
        return Buffer(signed_work).copy();
    }
    Result send(const Bytes &signed_work) const {
        transit_retained_result out{};
        check(transit_retained_send(client_.get(), bytes_view(signed_work), &out));
        if (out.outcome == TRANSIT_RETAINED_PAGE)
            return Page{out.cursor, Buffer(out.arrow).copy(), out.rows};
        return out.outcome == TRANSIT_RETAINED_COMPLETE ? Phase::Complete : Phase::Cancelled;
    }
};
} // namespace transit::sdk::station::retained
