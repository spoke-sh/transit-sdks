#include <transit/retained.h>
#include "document_change.hpp"
#include "query_handle.hpp"

using namespace transit::sdk::catalog_detail;
namespace ld = transit::sdk::logical_detail;
namespace sd = transit::sdk::station_detail;

struct transit_retained_client {
    Worker worker;
    std::unique_ptr<sd::QueryHandle> native;
    ~transit_retained_client() {
        worker.close([&] { native.reset(); });
    }
    Json request(const char *name, Json value, bool mutation = false) {
        require(bool(native), "retained-client");
        const auto action = ld::encode(tag("retained", tag(name, std::move(value))));
        const auto bytes = native->call(action, mutation);
        try {
            const auto reply = ld::parse(bytes);
            reply.fields({"retained"});
            return reply.at("retained");
        } catch (...) {
            if (mutation) fail(TRANSIT_SDK_UNKNOWN_OUTCOME, "retained-response");
            throw;
        }
    }
};

namespace {
constexpr size_t signed_limit = 16384;
const char *kind_name(transit_retained_kind kind) {
    switch (kind) {
    case TRANSIT_RETAINED_TABLE:
        return "table";
    case TRANSIT_RETAINED_KV:
        return "kv";
    case TRANSIT_RETAINED_DOCUMENT:
        return "document";
    }
    fail(TRANSIT_SDK_INVALID_ARGUMENT, "retained-source-kind");
}
Json digest_value(const uint8_t (&bytes)[32]) { return Json::string(hex(Bytes(std::begin(bytes), std::end(bytes)))); }
void read_digest(const Json &value, uint8_t (&destination)[32]) {
    const auto bytes = unhex(value.string(), 32);
    require(bytes.size() == 32 && hex(bytes) == value.string(), "retained-digest");
    std::copy(bytes.begin(), bytes.end(), destination);
}
Json slot(const transit_retained_reference &ref) {
    require(ref.database && ref.schema && ref.object && ref.database != ref.schema && ref.database != ref.object &&
                ref.schema != ref.object,
            "retained-policy-objects");
    (void)kind_name(ref.kind);
    auto value = ld::parse(ref.slot, signed_limit);
    value.fields({"definition", "store", "upload", "job", "source", "request"});
    current(value.at("definition"));
    const auto store = decode_interpretation(value.at("store")).object;
    if (!value.at("upload").is_null()) {
        const auto upload = decode_interpretation(value.at("upload")).object;
        require(same_scope(store.scope, upload.scope) && store.branch == upload.branch && store.object != upload.object,
                "retained-upload-scope");
    }
    const auto &job = value.at("job");
    job.fields({"scope", "principal", "operation"});
    require(same_scope(store.scope, decode_scope(job.at("scope"))), "retained-job-scope");
    (void)job.at("principal").number(TRANSIT_CLIENT_MAX_COUNTER);
    (void)ld::wide(job.at("operation"), false);
    (void)value.at("source").number(UINT32_MAX);
    (void)decode_content(value.at("request"));
    return value;
}
Json encode_cursor(const transit_retained_cursor &cursor) {
    Json source;
    if (cursor.index) {
        source = Json::object({{"basis", digest_value(cursor.basis)}, {"schema", digest_value(cursor.schema)}});
    } else {
        const auto empty = [](const auto &digest) {
            return std::all_of(std::begin(digest), std::end(digest), [](uint8_t b) { return b == 0; });
        };
        require(!cursor.rows && !cursor.done && empty(cursor.previous) && empty(cursor.basis) && empty(cursor.schema),
                "retained-initial-cursor");
    }
    return Json::object({{"index", wide(cursor.index, true)},
                         {"rows", wide(cursor.rows, true)},
                         {"done", Json::boolean(cursor.done)},
                         {"source", std::move(source)},
                         {"previous", digest_value(cursor.previous)}});
}
transit_retained_result page(const Json &value) {
    value.fields({"cursor", "rows", "total", "arrow", "basis", "schema", "commitments"});
    transit_retained_result result{};
    auto &cursor = result.cursor;
    const auto &c = value.at("cursor");
    c.fields({"index", "rows", "done", "source", "previous"});
    cursor.index = ld::wide(c.at("index"), false);
    cursor.rows = ld::wide(c.at("rows"));
    cursor.done = c.at("done").boolean();
    read_digest(c.at("previous"), cursor.previous);
    const auto &source = c.at("source");
    source.fields({"schema", "basis"});
    read_digest(source.at("basis"), cursor.basis);
    read_digest(source.at("schema"), cursor.schema);
    require(equal(source.at("basis"), value.at("basis")) && equal(source.at("schema"), value.at("schema")) &&
                cursor.done == !value.at("total").is_null() &&
                (!cursor.done || ld::wide(value.at("total")) == cursor.rows),
            "retained-page-evidence");
    result.rows = static_cast<uint8_t>(value.at("rows").number(UINT8_MAX));
    value.at("arrow").fields({"base64"});
    if (!value.at("commitments").is_null()) {
        const auto &pair = value.at("commitments").array(2);
        require(pair.size() == 2, "retained-commitments");
        for (size_t i = 0; i < pair.size(); ++i)
            read_digest(pair[i], result.commitments[i]);
        result.has_commitments = true;
    }
    result.arrow = owned(sd::read_binary_value(value.at("arrow")));
    return result;
}
Json read_source(const transit_retained_reference &ref) {
    return Json::object({{"kind", Json::string(kind_name(ref.kind))},
                         {"authority", Json::object({{"database", wide(ref.database)}, {"schema", wide(ref.schema)},
                                                     {"table", wide(ref.object)}})}});
}
enum class Action { Read, ReadPair, Status, Cancel };
transit_sdk_error prepare(transit_retained_client *client, const transit_retained_reference *ref,
                          const transit_retained_cursor *cursor, transit_sdk_buffer *out, Action action,
                         const transit_retained_reference *second = nullptr) {
    Uninterruptible guard;
    if (out)
        *out = {};
    return boundary([&] {
        require(client && ref && out && (action == Action::Cancel || action == Action::Status || cursor), "retained-prepare");
        require(action != Action::ReadPair || second, "retained-second-source");
        client->worker.run([&] {
            Json payload = Json::object({{"slot", slot(*ref)}});
            if (action == Action::Cancel) {
                payload.members.emplace_back("database", wide(ref->database));
            } else {
                if (action == Action::Status || second) {
                    auto sources = Json::array();
                    sources.items.push_back(read_source(*ref));
                    if (second) {
                        require(equal(payload.at("slot"), slot(*second)), "retained-job-scope");
                        sources.items.push_back(read_source(*second));
                    }
                    payload.members.emplace_back("sources", std::move(sources));
                } else {
                    auto source = read_source(*ref);
                    for (auto &field : source.members)
                        payload.members.push_back(std::move(field));
                }
                if (cursor)
                    payload.members.emplace_back("cursor", encode_cursor(*cursor));
            }
            const char *operation = action == Action::Cancel ? "cancel" : action == Action::Status ? "status" : second ? "read_pair" : "read";
            const auto reply = client->request(operation, std::move(payload));
            reply.fields({"prepared"});
            const auto &signed_work = reply.at("prepared").string();
            require(!signed_work.empty() && signed_work.size() <= signed_limit, "retained-signed-size");
            *out = owned(sd::json(signed_work));
        });
    });
}
} // namespace

extern "C" {
transit_sdk_error transit_retained_open(const transit_sdk_config *config, const transit_sdk_credential *identity,
                                        transit_station_catalog_connection connection, const char *result_url,
                                        transit_retained_client **out) {
    Uninterruptible guard;
    if (out)
        *out = nullptr;
    return boundary([&] {
        require(config && identity && out && config->sdk_version == TRANSIT_SDK_VERSION, "retained-config");
        credential(*identity);
        require(identity->realm == connection.scope.resource.realm, "retained-realm");
        auto client = std::make_unique<transit_retained_client>();
        client->worker.run([&] {
            client->native = std::make_unique<sd::QueryHandle>(config->native_directory);
            auto retained = Json::object({{"url", Json::string(text(result_url, 2048))},
                                          {"connection", connection_wire(connection, identity->principal)}});
            auto options =
                Json::object({{"timeout_ms", Json::integer(config->timeout_ms)}, {"retained", std::move(retained)}});
            client->native->open(text(config->url, 2048), identity->seed_file, ld::encode(options));
        });
        *out = client.release();
    });
}
void transit_retained_destroy(transit_retained_client *client) {
    Uninterruptible guard;
    delete client;
}
transit_sdk_error transit_retained_prepare_read(transit_retained_client *client, const transit_retained_reference *ref,
                                                const transit_retained_cursor *cursor, transit_sdk_buffer *out) {
    return prepare(client, ref, cursor, out, Action::Read);
}
transit_sdk_error transit_retained_prepare_read_pair(transit_retained_client *client, const transit_retained_reference *first,
                                                     const transit_retained_reference *second,
                                                     const transit_retained_cursor *cursor, transit_sdk_buffer *out) {
    return prepare(client, first, cursor, out, Action::ReadPair, second);
}
transit_sdk_error transit_retained_prepare_status(transit_retained_client *client, const transit_retained_reference *first,
                                                 const transit_retained_reference *second, transit_sdk_buffer *out) {
    return prepare(client, first, nullptr, out, Action::Status, second);
}
transit_sdk_error transit_retained_prepare_select(transit_retained_client *client, transit_sdk_bytes queue,
        transit_sdk_bytes source, transit_sdk_bytes sql, const transit_logical_atom *const *parameters,
        size_t count, transit_select_operations ids, transit_select_publication *out) {
    Uninterruptible guard;
    if (out) *out = {};
    return boundary([&] {
        require(client && out && (count == 0 || parameters) && count <= 65, "select-parameters");
        require(sql.data && sql.size > 0 && sql.size <= 65536, "select-sql");
        require(ids.job && ids.pin && ids.append && ids.job != ids.pin && ids.job != ids.append && ids.pin != ids.append, "select-operations");
        require(!ids.release || (ids.release != ids.job && ids.release != ids.pin && ids.release != ids.append), "select-operations");
        client->worker.run([&] {
            auto values = Json::array();
            ld::Budget budget(65536);
            for (size_t i = 0; i < count; ++i)
                values.items.push_back(parameters[i] ? ld::atom_json(*parameters[i],budget) : Json{});
            const std::string text(reinterpret_cast<const char *>(sql.data), sql.size);
            ld::utf8(text);
            auto input = Json::object({{"queue", ld::parse(queue,65536)}, {"source",ld::parse(source,65536)},
                {"sql",Json::string(text)},{"parameters",std::move(values)},{"operations",Json::object({
                    {"job",wide(ids.job)},{"pin",wide(ids.pin)},{"release",ids.release ? wide(ids.release) : Json{}},{"append",wide(ids.append)}})}});
            const auto reply = client->request("prepare_select",std::move(input));
            reply.fields({"selection"});
            const auto &value = reply.at("selection");
            value.fields({"saved","slot","authority","kind"});
            const auto &auth = value.at("authority");
            auth.fields({"database","schema","table"});
            const auto slot_bytes = sd::json(ld::encode(value.at("slot")));
            const auto db = ld::wide(auth.at("database"),false);
            const auto schema = ld::wide(auth.at("schema"),false);
            const auto object = ld::wide(auth.at("table"),false);
            const auto &tag = value.at("kind").string();
            transit_retained_kind kind;
            if (tag == "table") kind = TRANSIT_RETAINED_TABLE;
            else if (tag == "kv") kind = TRANSIT_RETAINED_KV;
            else if (tag == "document") kind = TRANSIT_RETAINED_DOCUMENT;
            else fail(TRANSIT_SDK_INCOMPATIBLE_NATIVE, "retained-source-kind");
            (void)slot({view(slot_bytes),db,schema,object,kind});
            const auto &saved = value.at("saved").string();
            require(!saved.empty() && saved.size() <= 65536, "select-publication");
            transit_sdk_buffer result = owned(sd::json(saved));
            try { *out = {result,owned(slot_bytes),db,schema,object,kind}; }
            catch (...) { transit_sdk_buffer_release(&result); throw; }
        });
    });
}
transit_sdk_error transit_retained_publish_select(transit_retained_client *client, transit_sdk_bytes saved,
        transit_select_enqueued *out) {
    Uninterruptible guard;
    if (out) *out = {};
    return boundary([&] {
        require(client && out && saved.data && saved.size && saved.size <= 65536, "select-publication");
        client->worker.run([&] {
            const std::string text(reinterpret_cast<const char *>(saved.data),saved.size);
            const auto reply = client->request("publish_select",Json::string(text),true);
            try {
                reply.fields({"enqueued"});
                const auto &receipt = reply.at("enqueued");
                receipt.fields({"append","first","next","accepted","observed_ms"});
                const auto &append = receipt.at("append");
                append.fields({"target","operation","kind","producer","rows","payload","capture"});
                auto first = ld::wide(receipt.at("first")), next = ld::wide(receipt.at("next"),false);
                require(append.at("kind").string()=="queue" && append.at("rows").string()=="1" &&
                        append.at("producer").is_null() && append.at("capture").is_null() && next - 1 == first, "select-queue-receipt");
                const auto &at = receipt.at("accepted");
                at.fields({"partition","next_lsn"});
                *out = {ld::wide(append.at("operation").at("operation"),false),first,next,
                        {ld::wide(at.at("partition"),false),ld::wide(at.at("next_lsn"),false)}};
            } catch (...) { fail(TRANSIT_SDK_UNKNOWN_OUTCOME,"select-queue-receipt"); }
        });
    });
}
transit_sdk_error transit_retained_prepare_cancel(transit_retained_client *client,
                                                  const transit_retained_reference *ref, transit_sdk_buffer *out) {
    return prepare(client, ref, nullptr, out, Action::Cancel);
}
transit_sdk_error transit_retained_send(transit_retained_client *client, transit_sdk_bytes saved,
                                        transit_retained_result *out) {
    Uninterruptible guard;
    if (out)
        *out = {};
    return boundary([&] {
        require(client && out, "retained-send");
        client->worker.run([&] {
            const auto work = ld::parse(saved, signed_limit);
            const auto &action = work.at("action");
            const auto &kind = action.variant().first;
            const bool cancel = kind == "cancel";
            const bool status = kind == "status";
            require(status || cancel || kind == "read", "retained-signed-action");
            const auto serialized = std::string(reinterpret_cast<const char *>(saved.data), saved.size);
            const auto reply = client->request("send", Json::string(serialized), cancel);
            if (cancel || status) {
                reply.fields({"phase"});
                const auto &phase = reply.at("phase").string();
                if (phase == "complete")
                    out->outcome = TRANSIT_RETAINED_COMPLETE;
                else if (phase == "cancelled")
                    out->outcome = TRANSIT_RETAINED_CANCELLED;
                else if (phase == "rejected")
                    out->outcome = TRANSIT_RETAINED_REJECTED;
                else if (status && phase == "running")
                    out->outcome = TRANSIT_RETAINED_RUNNING;
                else
                    fail(cancel ? TRANSIT_SDK_UNKNOWN_OUTCOME : TRANSIT_SDK_INCOMPATIBLE_NATIVE, "retained-phase");
            } else {
                reply.fields({"page"});
                *out = page(reply.at("page"));
            }
        });
    });
}
}
