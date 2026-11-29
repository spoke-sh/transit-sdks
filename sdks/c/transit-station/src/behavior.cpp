#include <transit/behavior.h>
#include "document_change.hpp"
#include <string_view>

using namespace transit::sdk::catalog_detail;
namespace ld = transit::sdk::logical_detail;
namespace station_detail = transit::sdk::station_detail;

namespace {
constexpr size_t binary_limit = 65536;
constexpr std::string_view alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
Json binary(transit_sdk_bytes input, size_t limit = binary_limit) {
    require(input.size <= limit && (input.data || input.size == 0), "station-bytes");
    std::string output;
    output.reserve((input.size + 2) / 3 * 4);
    for (size_t i = 0; i < input.size; i += 3) {
        const size_t count = std::min<size_t>(3, input.size - i);
        uint32_t bits = uint32_t(input.data[i]) << 16;
        if (count > 1)
            bits |= uint32_t(input.data[i + 1]) << 8;
        if (count > 2)
            bits |= input.data[i + 2];
        output += alphabet[bits >> 18];
        output += alphabet[(bits >> 12) & 63];
        output += count > 1 ? alphabet[(bits >> 6) & 63] : '=';
        output += count > 2 ? alphabet[bits & 63] : '=';
    }
    return Json::object({{"base64", Json::string(std::move(output))}});
}
Bytes bytes(const Json &value) {
    const auto &text = value.at("base64").string();
    require(text.size() <= (binary_limit + 2) / 3 * 4 && text.size() % 4 == 0, "station-binary-size");
    Bytes result;
    result.reserve(text.size() / 4 * 3);
    for (size_t i = 0; i < text.size(); i += 4) {
        uint32_t bits = 0;
        for (size_t j = 0; j < 4; ++j) {
            const size_t ix = text[i + j] == '=' ? 0 : alphabet.find(text[i + j]);
            require(ix < 64, "station-base64-digit");
            bits = (bits << 6) | static_cast<uint32_t>(ix);
        }
        result.push_back(uint8_t(bits >> 16));
        if (text[i + 2] != '=')
            result.push_back(uint8_t(bits >> 8));
        if (text[i + 3] != '=')
            result.push_back(uint8_t(bits));
    }
    require(result.size() <= binary_limit && binary(view(result)).at("base64").string() == text, "station-base64");
    return result;
}

transit_station_step_result settlement(const Json &result) {
    const auto &name = result.at("result").string();
    if (name == "idle")
        return TRANSIT_STATION_IDLE;
    if (name == "committed")
        return TRANSIT_STATION_COMMITTED;
    if (name == "recovering")
        return TRANSIT_STATION_RECOVERING;
    if (name == "blocked")
        return TRANSIT_STATION_BLOCKED;
    fail(TRANSIT_SDK_UNKNOWN_OUTCOME, "station-settlement");
}
transit_station_input_kind input_kind(const Json &value) {
    const auto &kind = value.string();
    if (kind == "cast")
        return TRANSIT_STATION_CAST;
    if (kind == "call")
        return TRANSIT_STATION_CALL;
    if (kind == "reply")
        return TRANSIT_STATION_REPLY;
    if (kind == "cancel")
        return TRANSIT_STATION_CANCEL;
    if (kind == "timeout")
        return TRANSIT_STATION_TIMEOUT;
    fail(TRANSIT_SDK_INCOMPATIBLE_NATIVE, "station-input-kind");
}

transit_station_operation operation(const Json &v) {
    return {decode_scope(v.at("scope")), v.at("principal").number(TRANSIT_CLIENT_MAX_COUNTER),
            ld::wide(v.at("operation"), false)};
}
transit_station_partition partition(const Json &v) {
    current(v.at("definition"));
    return {decode_interpretation(v.at("interpretation")), static_cast<uint32_t>(v.at("partition").number(UINT32_MAX))};
}
transit_station_message_origin origin(const Json &v) {
    transit_station_message_origin result{};
    if (v.is_null())
        return result;
    const auto &[kind, data] = v.variant();
    if (kind == "external" || kind == "observer") {
        result.kind = kind == "external" ? TRANSIT_ORIGIN_EXTERNAL : TRANSIT_ORIGIN_OBSERVER;
        result.principal = ld::wide(data);
        return result;
    }
    require(kind == "actor", "station-origin");
    result.kind = TRANSIT_ORIGIN_ACTOR;
    result.principal = ld::wide(data.at("principal"));
    result.realm = ld::wide(data.at("realm"), false);
    result.pid = ld::wide(data.at("pid"), false);
    result.generation = ld::wide(data.at("generation"), false);
    result.code = static_cast<uint32_t>(data.at("code").number(UINT32_MAX, false));
    result.has_workload = !data.at("workload").is_null();
    if (result.has_workload) {
        const auto &s = data.at("workload").string();
        const auto raw = unhex(s, 32);
        require(raw.size() == 32 && hex(raw) == s, "station-origin-workload");
        std::copy(raw.begin(), raw.end(), result.workload);
    }
    result.transaction = operation(data.at("transaction"));
    return result;
}
void done(const Json &result) { result.fields({"done"}); }
struct Session {
    transit_station_catalog_client *client;
    Json original;
    std::atomic<bool> busy{false};
    Session(transit_station_catalog_client *caller, const Json &binding) : client(caller), original(binding) {
        retain_catalog(client);
    }
    ~Session() { release_catalog(client); }
    Json invoke(const Json &action, bool mutation) {
        return station_action(client, StationSurface::behavior, action, mutation);
    }
};
struct Active {
    Session &session;
    explicit Active(Session &state) : session(state) {
        if (session.busy.exchange(true))
            fail(TRANSIT_SDK_BUSY, "station-session");
    }
    ~Active() { session.busy.store(false); }
};
} // namespace
transit_station_operation station_detail::read_operation(const Json &v) { return operation(v); }
transit_station_partition station_detail::read_partition(const Json &v) { return partition(v); }
Json station_detail::binary_value(transit_sdk_bytes value, size_t limit) { return binary(value, limit); }
Bytes station_detail::read_binary_value(const Json &value) { return bytes(value); }

struct transit_station_row {
    ld::Arena arena;
    std::vector<transit_station_row_cell> cells;
};
struct transit_station_document_head {
    Json cut;
    transit_station_document_version version;
};
struct transit_station_binding {
    Json original;
};
struct transit_station_behavior {
    std::shared_ptr<Session> session;
};
struct transit_station_turn {
    std::atomic<size_t> references{1};
    std::atomic<bool> closed{false};
    std::thread::id owner = std::this_thread::get_id();
    std::shared_ptr<Session> session;
    Json scope;
    transit_station_turn(std::shared_ptr<Session> session_, Json scope_)
        : session(std::move(session_)), scope(std::move(scope_)) {}
    Json work(Json action) {
        if (closed.load())
            fail(TRANSIT_SDK_TURN_EXPIRED, "station-turn");
        if (owner != std::this_thread::get_id())
            fail(TRANSIT_SDK_BUSY, "station-callback-thread");
        return session->invoke(tag("apply", Json::object({{"scope", scope}, {"work", std::move(action)}})), false);
    }
};

Json station_detail::apply_work(transit_station_turn *turn, Json action) {
    require(turn, "station-turn");
    return turn->work(std::move(action));
}

extern "C" {
transit_sdk_error transit_station_binding_restore(transit_sdk_bytes saved, transit_station_binding **out) {
    if (out)
        *out = nullptr;
    return boundary([&] {
        require(out, "station-binding");
        auto binding = std::make_unique<transit_station_binding>();
        binding->original = ld::parse(saved, 65536);
        validate("BehaviorAction", tag("bind", binding->original));
        const auto &actor = binding->original.at("actor");
        const auto &activation = binding->original.at("activation");
        const auto &connection = actor.at("connection");
        current(actor.at("definition"));
        const auto &table_name = actor.at("table_name").string();
        require(!table_name.empty() && table_name.find('\0') == std::string::npos, "station-table-name");
        const auto realm = connection.at("scope").at("realm").number(TRANSIT_CLIENT_MAX_COUNTER, false);
        const auto principal = connection.at("principal").number(TRANSIT_CLIENT_MAX_COUNTER);
        const bool matches_workload = actor.at("workload_policy").string() == "fixed"
                                          ? equal(actor.at("workload"), activation.at("workload"))
                                          : actor.at("workload").is_null() && !activation.at("workload").is_null();
        require(ld::wide(activation.at("realm"), false) == realm && ld::wide(activation.at("principal")) == principal &&
                    ld::wide(activation.at("generation"), false) > 0 && equal(actor.at("pid"), activation.at("pid")) &&
                    equal(actor.at("code"), activation.at("code")) &&
                    matches_workload && activation.at("input").is_null(),
                "station-binding-identity");
        *out = binding.release();
    });
}
transit_sdk_error transit_station_binding_connection(const transit_station_binding *binding, Connection *out,
                                                     uint64_t *principal) {
    if (out)
        *out = {};
    if (principal)
        *principal = 0;
    return boundary([&] {
        require(binding && out && principal, "station-binding");
        const auto &value = binding->original.at("actor").at("connection");
        *out = decode_connection(value);
        *principal = value.at("principal").number(TRANSIT_CLIENT_MAX_COUNTER);
    });
}
transit_sdk_error transit_station_binding_actor(const transit_station_binding *binding, uint64_t *pid,
                                                const char **table_name) {
    return boundary([&] {
        require(binding && pid && table_name, "station-actor");
        const auto &actor = binding->original.at("actor");
        *pid = ld::wide(actor.at("pid"));
        *table_name = actor.at("table_name").string().c_str();
    });
}
transit_sdk_error transit_station_binding_export(const transit_station_binding *binding, transit_sdk_buffer *out) {
    if (out)
        *out = {};
    return boundary([&] {
        require(binding && out, "station-binding");
        *out = owned(station_detail::json(ld::encode(binding->original, 65536)));
    });
}
void transit_station_binding_destroy(transit_station_binding *binding) { delete binding; }
transit_sdk_error transit_station_behavior_bind(transit_station_catalog_client *client,
                                                const transit_station_binding *binding,
                                                transit_station_behavior **out) {
    Uninterruptible guard;
    if (out)
        *out = nullptr;
    return boundary([&] {
        require(client && binding && out, "station-bind");
        auto handle = std::make_unique<transit_station_behavior>();
        handle->session = std::make_shared<Session>(client, binding->original);
        done(handle->session->invoke(tag("bind", binding->original), false));
        *out = handle.release();
    });
}
void transit_station_behavior_destroy(transit_station_behavior *behavior) { delete behavior; }
transit_sdk_error transit_station_behavior_bootstrap(transit_station_behavior *handle) {
    Uninterruptible guard;
    return boundary([&] {
        require(handle, "station-bootstrap");
        Active active(*handle->session);
        done(handle->session->invoke(tag("bootstrap"), true));
    });
}
transit_sdk_error transit_station_behavior_retry_blocked(transit_station_behavior *handle) {
    Uninterruptible guard;
    return boundary([&] {
        require(handle, "station-retry");
        Active active(*handle->session);
        done(handle->session->invoke(tag("retry_blocked"), true));
    });
}
transit_sdk_error transit_station_behavior_release_input(transit_station_behavior *handle, uint64_t turn,
                                                         transit_sdk_buffer *out) {
    Uninterruptible guard;
    if (out)
        *out = {};
    return boundary([&] {
        require(handle && out && turn, "station-release-input");
        Active active(*handle->session);
        const auto result = handle->session->invoke(tag("release_input", wide(turn)), true);
        try {
            const auto &receipt = result.at("released"), &release = receipt.at("release");
            const auto &claim = release.at("claim"), &owner = release.at("operation");
            const auto &actor = handle->session->original.at("actor"), &connection = actor.at("connection");
            const auto &before = claim.at("accepted"), &after = receipt.at("accepted");
            require(equal(claim.at("claim").at("target"), actor.at("inbox")) &&
                        equal(owner.at("scope"), connection.at("scope")) &&
                        equal(owner.at("principal"), connection.at("principal")) &&
                        equal(before.at("partition"), after.at("partition")) &&
                        ld::wide(after.at("next_lsn")) > ld::wide(before.at("next_lsn")),
                    "station-release-identity");
            *out = owned(station_detail::json(ld::encode(receipt, max_result)));
        } catch (...) {
            fail(TRANSIT_SDK_UNKNOWN_OUTCOME, "station-release-receipt");
        }
    });
}
transit_sdk_error transit_station_behavior_inspect(transit_station_behavior *handle, transit_station_progress *out) {
    Uninterruptible guard;
    if (out)
        *out = {};
    return boundary([&] {
        require(handle && out, "station-inspect");
        Active active(*handle->session);
        const auto result = handle->session->invoke(tag("inspect"), false);
        const auto &state = result.at("state");
        *out = {ld::wide(state.at("next_turn")), ld::wide(state.at("completed"), true),
                state.at("initialized").boolean(), state.at("blocked").boolean(), state.at("retired").boolean()};
    });
}
void transit_station_turn_retain(transit_station_turn *turn) {
    if (turn)
        turn->references.fetch_add(1, std::memory_order_relaxed);
}
void transit_station_turn_release(transit_station_turn *turn) {
    if (turn && turn->references.fetch_sub(1, std::memory_order_acq_rel) == 1)
        delete turn;
}
transit_sdk_error transit_station_behavior_step(transit_station_behavior *handle, transit_station_failure policy,
                                                transit_station_callback callback, void *context,
                                                transit_station_step_result *out) {
    Uninterruptible guard;
    return boundary([&] {
        require(handle && callback && out && (policy == TRANSIT_STATION_BLOCK_INPUT || policy == TRANSIT_STATION_STOP),
                "station-step");
        auto session = handle->session;
        Active active(*session);
        const auto opened =
            session->invoke(tag("open", Json::string(policy == TRANSIT_STATION_STOP ? "stop" : "block_input")), true);
        if (opened.variant().first == "result") {
            *out = settlement(opened);
            return;
        }
        const auto &event = opened.at("ready");
        const auto &scope = event.at("scope");
        transit_station_input input{};
        Bytes payload;
        std::unique_ptr<transit_station_turn, decltype(&transit_station_turn_release)> turn(
            nullptr, transit_station_turn_release);
        try {
            const auto &actor = session->original.at("actor");
            require(equal(actor.at("inbox"), event.at("source").at("target")), "station-input-queue");
            require(ld::wide(scope.at("principal"), true) ==
                            actor.at("connection").at("principal").number(TRANSIT_CLIENT_MAX_COUNTER) &&
                        scope.at("generation").string() == session->original.at("activation").at("generation").string(),
                    "station-activation");
            payload = bytes(event.at("input"));
            const auto &source = event.at("source");
            input.kind = input_kind(event.at("kind"));
            input.turn = ld::wide(scope.at("turn"), false);
            input.claim_turn = ld::wide(event.at("claim_turn"), false);
            input.correlation = ld::wide(event.at("correlation"));
            input.body = view(payload);
            input.origin = origin(event.at("origin"));
            input.queue = partition(source.at("target"));
            input.operation = operation(source.at("operation"));
            input.ordinal = static_cast<uint32_t>(source.at("ordinal").number(UINT32_MAX));
            require(input.claim_turn <= input.turn &&
                        same_scope(input.operation.scope, input.queue.interpretation.object.scope),
                    "station-claim-turn");
            turn.reset(new transit_station_turn(session, scope));
        } catch (...) {
            fail(TRANSIT_SDK_UNKNOWN_OUTCOME, "station-open-receipt");
        }
        const auto handled = boundary([&] {
            const auto error = callback(context, turn.get(), &input);
            if (error.kind != TRANSIT_SDK_OK)
                throw Failure{error};
        });
        turn->closed.store(true);
        const auto result = session->invoke(tag(handled.kind == TRANSIT_SDK_OK ? "finish" : "fail", scope), true);
        *out = settlement(result);
        if (handled.kind != TRANSIT_SDK_OK)
            throw Failure{handled};
    });
}
transit_sdk_error transit_station_turn_get(transit_station_turn *turn, transit_sdk_bytes key, bool *found,
                                           transit_sdk_buffer *out) {
    if (found)
        *found = false;
    if (out)
        *out = {};
    return boundary([&] {
        require(turn && found && out, "station-get");
        const auto result = turn->work(tag("get", binary(key)));
        const auto &value = result.at("value");
        if (!value.is_null()) {
            *out = owned(bytes(value));
            *found = true;
        }
    });
}
transit_sdk_error transit_station_turn_put(transit_station_turn *turn, transit_sdk_bytes key, transit_sdk_bytes value) {
    return boundary([&] {
        require(turn, "station-put");
        done(turn->work(tag("put", Json::object({{"key", binary(key)}, {"value", binary(value)}}))));
    });
}
transit_sdk_error transit_station_turn_delete(transit_station_turn *turn, transit_sdk_bytes key) {
    return boundary([&] {
        require(turn, "station-delete");
        done(turn->work(tag("delete", binary(key))));
    });
}
transit_sdk_error transit_station_turn_journal(transit_station_turn *turn, transit_sdk_bytes value) {
    return boundary([&] {
        require(turn, "station-journal");
        done(turn->work(tag("journal", binary(value))));
    });
}
transit_sdk_error transit_station_turn_emit(transit_station_turn *turn, transit_sdk_bytes value) {
    return boundary([&] {
        require(turn, "station-emit");
        done(turn->work(tag("emit", binary(value))));
    });
}
transit_sdk_error transit_station_turn_table(transit_station_turn *turn, const char *sql,
                                             const transit_station_parameter *parameters, size_t count) {
    return boundary([&] {
        require(turn && sql && count <= 128 && (parameters || count == 0), "station-table");
        Json values = Json::array();
        for (size_t i = 0; i < count; ++i) {
            const auto &p = parameters[i];
            require((p.type == nullptr) == (p.value == nullptr), "station-table-parameter");
            values.items.push_back(
                p.type ? Json::object({{"type", ld::type_json(*p.type)}, {"atom", ld::atom_json(*p.value)}}) : Json{});
        }
        done(turn->work(
            tag("table", Json::object({{"sql", Json::string(text(sql, 65536))}, {"parameters", std::move(values)}}))));
    });
}
transit_sdk_error transit_station_turn_read_table(transit_station_turn *turn, const transit_station_row_cell *key,
                                                  size_t count, transit_station_row **out) {
    if (out)
        *out = nullptr;
    return boundary([&] {
        require(turn && out && count <= 128 && (key || !count), "station-read-table");
        Json fields = Json::array();
        ld::Budget descriptors(256), values(65536);
        for (size_t i = 0; i < count; ++i)
            fields.items.push_back(Json::object({{"field", ld::field_json(key[i].field, descriptors, 0)},
                                                 {"cell", ld::cell_json(key[i].cell, values, 0)}}));
        const auto response = turn->work(tag("read_table", std::move(fields)));
        const auto &row = response.at("row");
        if (row.is_null())
            return;
        auto owner = std::make_unique<transit_station_row>();
        for (const auto &entry : row.array(128))
            owner->cells.push_back(
                {ld::field_from(entry.at("field"), owner->arena), ld::cell_from(entry.at("cell"), owner->arena)});
        *out = owner.release();
    });
}
transit_sdk_error transit_station_row_get(const transit_station_row *row, const transit_station_row_cell **cells,
                                          size_t *count) {
    return boundary([&] {
        require(row && cells && count, "station-row");
        *cells = row->cells.data();
        *count = row->cells.size();
    });
}
void transit_station_row_destroy(transit_station_row *row) { delete row; }
transit_sdk_error transit_station_turn_document_head(transit_station_turn *turn, transit_document_id id,
                                                     transit_station_document_head **out) {
    if (out)
        *out = nullptr;
    return boundary([&] {
        require(turn && out, "station-document");
        const auto document = station_detail::document_id(id);
        const auto &selected = turn->session->original.at("actor").at("document");
        require(!selected.is_null(), "station-document-partition");
        const auto response = turn->work(tag("document_head", Json::string(document)));
        const auto &head = response.at("document_head");
        if (head.is_null())
            return;
        const auto &[kind, value] = head.variant();
        require(kind == "live" || kind == "deleted", "document-head-kind");
        auto owner = std::make_unique<transit_station_document_head>();
        const bool deleted = kind == "deleted";
        const auto &cut = value.at(deleted ? "previous" : "cut");
        const auto &target = cut.at("target");
        const auto &partition = target.at("partition");
        const auto &basis = partition.at("interpretation"), &current_basis = selected.at("interpretation");
        const auto revision = ld::wide(basis.at("revision")),
                   selected_revision = ld::wide(current_basis.at("revision"));
        require(target.at("document").string() == document &&
                    equal(partition.at("definition"), selected.at("definition")) &&
                    equal(partition.at("partition"), selected.at("partition")) &&
                    equal(basis.at("object"), current_basis.at("object")) &&
                    (revision < selected_revision || equal(basis, current_basis)),
                "document-head-target");
        auto &v = owner->version;
        v.document = id;
        v.merge_epoch = ld::wide(cut.at("merge_epoch"));
        v.retained_from = ld::wide(cut.at("retained_from"));
        v.revision = ld::wide(cut.at("accepted_revision"));
        v.deleted = deleted;
        const auto &accepted = cut.at("accepted");
        require(v.retained_from <= v.revision && ld::wide(accepted.at("next_lsn")), "document-head-cut");
        if (deleted) {
            v.deleted_revision = ld::wide(value.at("deleted_revision"));
            const auto &position = value.at("accepted");
            require(v.deleted_revision > v.revision && v.deleted_revision - v.revision == 1 &&
                        equal(accepted.at("partition"), position.at("partition")) &&
                        ld::wide(position.at("next_lsn")) > ld::wide(accepted.at("next_lsn")),
                    "document-head-deletion");
        } else
            v.unresolved_conflicts = static_cast<uint16_t>(value.at("unresolved_conflicts").number(UINT16_MAX));
        owner->cut = cut;
        *out = owner.release();
    });
}
transit_sdk_error transit_station_document_head_get(const transit_station_document_head *head,
                                                    transit_station_document_version *out) {
    return boundary([&] {
        require(head && out, "document-head");
        *out = head->version;
    });
}
void transit_station_document_head_destroy(transit_station_document_head *head) { delete head; }
transit_sdk_error transit_station_turn_document_delete(transit_station_turn *turn,
                                                       const transit_station_document_head *head) {
    return boundary([&] {
        require(turn && head && !head->version.deleted, "document-live-head");
        done(turn->work(tag("document_delete", head->cut)));
    });
}
transit_sdk_error transit_station_turn_document_causal(transit_station_turn *turn, transit_document_basis basis,
                                                       const transit_document_causal *change) {
    return boundary([&] {
        require(turn && change, "document-causal");
        done(turn->work(tag("document_change", station_detail::document_change(basis, *change))));
    });
}
transit_sdk_error transit_station_turn_document_ordered(transit_station_turn *turn, transit_document_basis basis,
                                                        const transit_document_ordered *change) {
    return boundary([&] {
        require(turn && change, "document-ordered");
        done(turn->work(tag("document_change", station_detail::document_change(basis, *change))));
    });
}
transit_sdk_error transit_station_turn_cast(transit_station_turn *turn, const transit_station_binding *peer,
                                            transit_sdk_bytes payload) {
    return boundary([&] {
        require(turn && peer, "station-cast");
        const auto &actor = peer->original.at("actor");
        done(turn->work(
            tag("cast",
                Json::object({{"pid", actor.at("pid")}, {"inbox", actor.at("inbox")}, {"payload", binary(payload)}}))));
    });
}
transit_sdk_error transit_station_turn_call(transit_station_turn *turn, const transit_station_binding *peer,
                                            transit_sdk_bytes payload, const uint64_t *deadline_ms,
                                            const uint64_t *observer, uint64_t *correlation) {
    return boundary([&] {
        require(turn && peer && correlation, "station-call");
        const auto &actor = peer->original.at("actor");
        const auto message =
            Json::object({{"pid", actor.at("pid")}, {"inbox", actor.at("inbox")}, {"payload", binary(payload)}});
        const auto result =
            turn->work(tag("call", Json::object({{"message", message},
                                                 {"deadline_ms", deadline_ms ? wide(*deadline_ms) : Json{}},
                                                 {"observer", observer ? wide(*observer) : Json{}}})));
        *correlation = ld::wide(result.at("correlation"));
    });
}
transit_sdk_error transit_station_turn_reply(transit_station_turn *turn, const transit_station_binding *peer,
                                             transit_sdk_bytes payload) {
    return boundary([&] {
        require(turn && peer, "station-reply");
        done(turn->work(tag(
            "reply", Json::object({{"inbox", peer->original.at("actor").at("inbox")}, {"payload", binary(payload)}}))));
    });
}
transit_sdk_error transit_station_turn_waiting(transit_station_turn *turn, uint64_t correlation, bool *found,
                                               transit_station_wait *out) {
    if (found)
        *found = false;
    if (out)
        *out = {};
    return boundary([&] {
        require(turn && found && out, "station-wait");
        const auto result = turn->work(tag("waiting", wide(correlation)));
        const auto &v = result.at("waiting");
        if (v.is_null())
            return;
        current(v.at("definition"));
        require(v.at("version").number(1, false) == 1, "station-wait-version");
        transit_station_wait value{};
        const auto &phase = v.at("phase").string();
        if (phase == "waiting")
            value.phase = TRANSIT_WAIT_WAITING;
        else if (phase == "replied")
            value.phase = TRANSIT_WAIT_REPLIED;
        else if (phase == "timed_out")
            value.phase = TRANSIT_WAIT_TIMED_OUT;
        else if (phase == "cancelled")
            value.phase = TRANSIT_WAIT_CANCELLED;
        else
            fail(TRANSIT_SDK_INCOMPATIBLE_NATIVE, "station-wait-phase");
        value.target_pid = ld::wide(v.at("target_pid"), false);
        value.target_inbox = partition(v.at("target_inbox"));
        value.created_turn = ld::wide(v.at("created_turn"), false);
        value.resolution_turn = ld::wide(v.at("resolution_turn"));
        if (!v.at("deadline_ms").is_null())
            value.deadline_ms = ld::wide(v.at("deadline_ms"), false);
        if (!v.at("observer").is_null())
            value.observer = ld::wide(v.at("observer"), false);
        *found = true;
        *out = value;
    });
}
transit_sdk_error transit_station_turn_cancel_wait(transit_station_turn *turn, uint64_t correlation) {
    return boundary([&] {
        require(turn, "station-cancel");
        done(turn->work(tag("cancel_wait", wide(correlation))));
    });
}
}
