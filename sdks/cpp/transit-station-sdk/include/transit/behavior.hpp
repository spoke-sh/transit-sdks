#pragma once
#include <transit/behavior.h>
#include <transit/catalog.hpp>
#include <transit/station_values.hpp>
#include <exception>
#include <functional>
#include <optional>

namespace transit::sdk::station {
class Capture;
class Binding {
    std::shared_ptr<transit_station_binding> original_;
    explicit Binding(transit_station_binding *p) : original_(p, transit_station_binding_destroy) {}

  public:
    static Binding restore(const Bytes &saved) {
        transit_station_binding *p = nullptr;
        check(transit_station_binding_restore(bytes_view(saved), &p));
        return Binding(p);
    }
    const transit_station_binding *native() const { return original_.get(); }
    Bytes save() const {
        transit_sdk_buffer b{};
        check(transit_station_binding_export(native(), &b));
        return Buffer(b).copy();
    }
    std::pair<catalog::Connection, uint64_t> caller() const {
        transit_station_catalog_connection c{};
        uint64_t principal = 0;
        check(transit_station_binding_connection(native(), &c, &principal));
        return {{{ResourceRef(c.scope.resource.realm, c.scope.resource.resource), c.scope.catalog},
                 c.audience,
                 c.branch,
                 c.has_role ? std::optional<uint64_t>(c.role) : std::nullopt},
                principal};
    }
    uint64_t pid() const {
        uint64_t pid;
        const char *name;
        check(transit_station_binding_actor(native(), &pid, &name));
        return pid;
    }
    std::string table_name() const {
        uint64_t pid;
        const char *name;
        check(transit_station_binding_actor(native(), &pid, &name));
        return name;
    }
};

using TableParameter = std::optional<std::pair<logical::Type, logical::Atom>>;
using TableRow = std::vector<std::pair<logical::Field, logical::Cell>>;
using DocumentId = std::array<uint8_t, 16>;
class DocumentHead {
    std::shared_ptr<transit_station_document_head> head_;

  public:
    explicit DocumentHead(transit_station_document_head *p) : head_(p, transit_station_document_head_destroy) {}
    transit_station_document_version version() const {
        transit_station_document_version v{};
        check(transit_station_document_head_get(head_.get(), &v));
        return v;
    }
    const transit_station_document_head *native() const { return head_.get(); }
};
struct Input {
    transit_station_input_kind kind;
    uint64_t turn, claim_turn, correlation;
    transit_station_partition queue;
    transit_station_operation operation;
    uint32_t ordinal;
    transit_station_message_origin origin;
    Bytes body;
};

class Behavior;
class Turn {
    std::shared_ptr<transit_station_turn> turn_;
    Input input_;
    friend class Behavior;
    Turn(transit_station_turn *turn, const transit_station_input &v)
        : input_{v.kind,      v.turn,    v.claim_turn, v.correlation,     v.queue,
                 v.operation, v.ordinal, v.origin,     copy_bytes(v.body)} {
        transit_station_turn_retain(turn);
        turn_ = std::shared_ptr<transit_station_turn>(turn, transit_station_turn_release);
    }

  public:
    const Input &input() const { return input_; }
    transit_station_turn *native() const { return turn_.get(); }
    std::optional<Bytes> get(const Bytes &key) const {
        transit_sdk_buffer b{};
        bool found = false;
        check(transit_station_turn_get(native(), bytes_view(key), &found, &b));
        if (!found)
            return {};
        return Buffer(b).copy();
    }
    void put(const Bytes &key, const Bytes &value) const {
        check(transit_station_turn_put(native(), bytes_view(key), bytes_view(value)));
    }
    void erase(const Bytes &key) const { check(transit_station_turn_delete(native(), bytes_view(key))); }
    void journal(const Bytes &bytes) const { check(transit_station_turn_journal(native(), bytes_view(bytes))); }
    void emit(const Bytes &bytes) const { check(transit_station_turn_emit(native(), bytes_view(bytes))); }
    void table(const std::string &sql, const std::vector<TableParameter> &parameters) const {
        checked_string(sql);
        std::vector<transit_station_parameter> input;
        for (const auto &p : parameters)
            input.push_back(p ? transit_station_parameter{&p->first.native(), &p->second.native()}
                              : transit_station_parameter{});
        check(transit_station_turn_table(native(), sql.c_str(), input.data(), input.size()));
    }
    std::optional<TableRow> read_table(const TableRow &key) const {
        std::vector<transit_station_row_cell> values;
        for (const auto &[f, cell] : key) {
            const auto name = transit_sdk_bytes{reinterpret_cast<const uint8_t *>(f.name.data()), f.name.size()};
            values.push_back(
                {{name, &f.type.native(), f.nullable, f.optional, f.max_characters.value_or(0)}, cell.native()});
        }
        transit_station_row *p = nullptr;
        check(transit_station_turn_read_table(native(), values.data(), values.size(), &p));
        if (!p)
            return {};
        std::unique_ptr<transit_station_row, decltype(&transit_station_row_destroy)> owner(p,
                                                                                           transit_station_row_destroy);
        const transit_station_row_cell *cells;
        size_t count;
        check(transit_station_row_get(p, &cells, &count));
        TableRow result;
        for (size_t i = 0; i < count; ++i) {
            const auto &f = cells[i].field;
            result.emplace_back(
                logical::Field{std::string(reinterpret_cast<const char *>(f.name.data), f.name.size),
                               logical::Type(*f.type), f.nullable, f.optional,
                               f.max_characters ? std::optional<uint32_t>(f.max_characters) : std::nullopt},
                logical::Cell(cells[i].cell));
        }
        return result;
    }
    std::optional<DocumentHead> document_head(const DocumentId &id) const {
        transit_document_id doc;
        std::copy(id.begin(), id.end(), doc.bytes);
        transit_station_document_head *p = nullptr;
        check(transit_station_turn_document_head(native(), doc, &p));
        if (!p)
            return {};
        return DocumentHead(p);
    }
    void change_document(transit_document_basis basis, const transit_document_causal &v) const {
        check(transit_station_turn_document_causal(native(), basis, &v));
    }
    void change_document(transit_document_basis basis, const transit_document_ordered &v) const {
        check(transit_station_turn_document_ordered(native(), basis, &v));
    }
    void delete_document(const DocumentHead &expected) const {
        check(transit_station_turn_document_delete(native(), expected.native()));
    }
    void cast(const Binding &peer, const Bytes &payload) const {
        check(transit_station_turn_cast(native(), peer.native(), bytes_view(payload)));
    }
    uint64_t call(const Binding &peer, const Bytes &payload, std::optional<uint64_t> deadline = {},
                  std::optional<uint64_t> observer = {}) const {
        uint64_t correlation;
        check(transit_station_turn_call(native(), peer.native(), bytes_view(payload), deadline ? &*deadline : nullptr,
                                        observer ? &*observer : nullptr, &correlation));
        return correlation;
    }
    void reply(const Binding &peer, const Bytes &payload) const {
        check(transit_station_turn_reply(native(), peer.native(), bytes_view(payload)));
    }
    std::optional<transit_station_wait> waiting(uint64_t correlation) const {
        transit_station_wait result;
        bool found;
        check(transit_station_turn_waiting(native(), correlation, &found, &result));
        return found ? std::optional<transit_station_wait>(result) : std::nullopt;
    }
    void cancel_wait(uint64_t correlation) const { check(transit_station_turn_cancel_wait(native(), correlation)); }
};

enum class Step {
    Idle = TRANSIT_STATION_IDLE,
    Committed = TRANSIT_STATION_COMMITTED,
    Recovering = TRANSIT_STATION_RECOVERING,
    Blocked = TRANSIT_STATION_BLOCKED
};
enum class FailurePolicy { BlockInput = TRANSIT_STATION_BLOCK_INPUT, Stop = TRANSIT_STATION_STOP };
class Behavior {
    std::unique_ptr<transit_station_behavior, decltype(&transit_station_behavior_destroy)> value_;
    explicit Behavior(transit_station_behavior *p) : value_(p, transit_station_behavior_destroy) {}

  public:
    static Behavior bind(catalog::Client &client, const Binding &binding) {
        transit_station_behavior *p = nullptr;
        check(transit_station_behavior_bind(client.native(), binding.native(), &p));
        return Behavior(p);
    }
    void bootstrap() { check(transit_station_behavior_bootstrap(value_.get())); }
    transit_station_progress inspect() const {
        transit_station_progress out;
        check(transit_station_behavior_inspect(value_.get(), &out));
        return out;
    }
    void retry_blocked() { check(transit_station_behavior_retry_blocked(value_.get())); }
    Bytes release_input(uint64_t original) {
        transit_sdk_buffer b;
        check(transit_station_behavior_release_input(value_.get(), original, &b));
        return Buffer(b).copy();
    }
    Step step(const std::function<void(Turn &)> &handler, FailurePolicy policy = FailurePolicy::BlockInput) {
        struct Context {
            const std::function<void(Turn &)> &handler;
            std::exception_ptr raised;
        } context{handler, {}};
        transit_station_step_result outcome;
        const auto status = transit_station_behavior_step(
            value_.get(), static_cast<transit_station_failure>(policy),
            [](void *ptr, transit_station_turn *native, const transit_station_input *input) -> transit_sdk_error {
                auto &c = *static_cast<Context *>(ptr);
                try {
                    Turn turn(native, *input);
                    c.handler(turn);
                    return {};
                } catch (...) {
                    c.raised = std::current_exception();
                    return error_value(TRANSIT_SDK_HANDLER_ERROR, "cpp-handler");
                }
            },
            &context, &outcome);
        if (context.raised && status.kind == TRANSIT_SDK_HANDLER_ERROR && std::strcmp(status.phase, "cpp-handler") == 0)
            std::rethrow_exception(context.raised);
        check(status);
        return static_cast<Step>(outcome);
    }
};
} // namespace transit::sdk::station
