#pragma once
#include <array>
#include <algorithm>
#include <optional>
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
using RevisionOperations = transit_revision_operations;
using Enqueued = transit_revision_enqueued;
struct RevisionPublication {
    Bytes saved;
    Reference reference;
};
struct Page {
    Cursor cursor;
    Bytes arrow;
    uint8_t rows;
    std::optional<std::array<std::array<uint8_t, 32>, 2>> commitments;
};
enum class Phase { Complete = TRANSIT_RETAINED_COMPLETE, Cancelled = TRANSIT_RETAINED_CANCELLED,
                   Running = TRANSIT_RETAINED_RUNNING, Rejected = TRANSIT_RETAINED_REJECTED };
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
    RevisionPublication prepare_revision(const Bytes &queue, const Bytes &source, const std::string &sql,
            const std::vector<std::optional<logical::Atom>> &parameters, RevisionOperations operations) const {
        std::vector<const transit_logical_atom *> atoms;
        atoms.reserve(parameters.size());
        for (const auto &parameter : parameters)
            atoms.push_back(parameter ? &parameter->native() : nullptr);
        transit_revision_publication value{};
        check(transit_retained_prepare_revision(client_.get(),bytes_view(queue),bytes_view(source),
            {reinterpret_cast<const uint8_t *>(sql.data()),sql.size()},atoms.data(),atoms.size(),operations,&value));
        Buffer saved(value.saved), slot(value.slot);
        return {saved.copy(), {slot.copy(),value.database,value.schema,value.object,Source::Document}};
    }
    Enqueued publish_revision(const Bytes &saved) const {
        Enqueued receipt{};
        check(transit_retained_publish_revision(client_.get(),bytes_view(saved),&receipt));
        return receipt;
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
    Bytes prepare_status(const Reference &first, const Reference *second = nullptr) const {
        const auto a = first.native();
        const auto b = second ? std::optional(second->native()) : std::nullopt;
        transit_sdk_buffer work{};
        check(transit_retained_prepare_status(client_.get(), &a, b ? &*b : nullptr, &work));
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
        if (out.outcome == TRANSIT_RETAINED_PAGE) {
            Page page{out.cursor, Buffer(out.arrow).copy(), out.rows, std::nullopt};
            if (out.has_commitments) {
                auto &members = page.commitments.emplace();
                for (size_t i = 0; i < members.size(); ++i)
                    std::copy_n(out.commitments[i], members[i].size(), members[i].begin());
            }
            return page;
        }
        return static_cast<Phase>(out.outcome);
    }
};
} // namespace transit::sdk::station::retained
