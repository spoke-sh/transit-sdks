#pragma once
#include <transit/station.hpp>
#include <transit/sdk_examples.h>
#include <functional>
#include <limits>
#include <iomanip>
#include <sstream>

namespace transit::sdk::examples {
using namespace station;
struct Add { uint64_t value; };
struct Read {};
struct Start {};
struct Total { uint64_t value; };
using CounterMessage = std::variant<Add, Read>;
using RequesterMessage = std::variant<Start, Total>;
struct Initialize {};
struct Insert { int64_t key; std::optional<int64_t> value; };
struct Rows {};
struct Advance {};
struct NotReady {};
struct Update { int64_t key; std::optional<int64_t> value; };
struct Delete { int64_t key; };
using QueryStart = std::variant<Start, NotReady>;
using QueryMessage = std::variant<Initialize, Insert, Rows, Advance, Update, Delete>;

// This is the application's C codec library, independent of native Transit ABI.
template<class T, class Wire> class ApplicationCodec : public Codec<T> {
protected:
    virtual transit_station_codec application_codec() const noexcept = 0;
    virtual Wire to_wire(const T &) const = 0;
    virtual T from_wire(const Wire &) const = 0;
public:
    const char *type_id() const noexcept override { return application_codec().type_id; }
    uint32_t version() const noexcept override { return application_codec().version; }
    size_t max_encoded_bytes() const noexcept override { return application_codec().max_encoded_bytes; }
    Bytes encode(const T &value) const override {
        const auto codec = application_codec(); const auto wire = to_wire(value); Bytes bytes(codec.max_encoded_bytes); size_t written = 0;
        check(codec.encode(codec.context, &wire, bytes.data(), bytes.size(), &written)); bytes.resize(written); return bytes;
    }
    T decode(const Bytes &value) const override {
        const auto codec = application_codec(); Wire wire{}; check(codec.decode(codec.context, bytes_view(value), &wire)); return from_wire(wire);
    }
};
class CounterCodec final : public ApplicationCodec<CounterMessage, transit_counter_message> {
    transit_station_codec application_codec() const noexcept override { return transit_example_counter_codec(); }
    transit_counter_message to_wire(const CounterMessage &value) const override {
        if (auto add = std::get_if<Add>(&value)) return {TRANSIT_COUNTER_ADD, add->value}; return {TRANSIT_COUNTER_READ, 0};
    }
    CounterMessage from_wire(const transit_counter_message &value) const override {
        if (value.tag == TRANSIT_COUNTER_ADD) return Add{value.value}; return Read{};
    }
};
class RequesterCodec final : public ApplicationCodec<RequesterMessage, transit_counter_message> {
    transit_station_codec application_codec() const noexcept override { return transit_example_requester_codec(); }
    transit_counter_message to_wire(const RequesterMessage &value) const override {
        if (auto total = std::get_if<Total>(&value)) return {TRANSIT_COUNTER_TOTAL, total->value}; return {TRANSIT_COUNTER_START, 0};
    }
    RequesterMessage from_wire(const transit_counter_message &value) const override {
        if (value.tag == TRANSIT_COUNTER_TOTAL) return Total{value.value}; return Start{};
    }
};
class TotalCodec final : public ApplicationCodec<Total, transit_counter_message> {
    transit_station_codec application_codec() const noexcept override { return transit_example_total_codec(); }
    transit_counter_message to_wire(const Total &value) const override { return {TRANSIT_COUNTER_TOTAL, value.value}; }
    Total from_wire(const transit_counter_message &value) const override { return {value.value}; }
};
class U64Codec final : public ApplicationCodec<uint64_t, uint64_t> {
    transit_station_codec application_codec() const noexcept override { return transit_example_u64_codec(); }
    uint64_t to_wire(const uint64_t &value) const override { return value; }
    uint64_t from_wire(const uint64_t &value) const override { return value; }
};
class QueryCodec final : public ApplicationCodec<QueryMessage, transit_query_message> {
public:
    transit_station_codec application_codec() const noexcept override { return transit_example_query_codec(); }
    transit_query_message to_wire(const QueryMessage &value) const override {
        if (auto insert = std::get_if<Insert>(&value)) return {TRANSIT_QUERY_INSERT, insert->key, insert->value.has_value(), insert->value.value_or(0)};
        if (auto update = std::get_if<Update>(&value)) return {TRANSIT_QUERY_UPDATE, update->key, update->value.has_value(), update->value.value_or(0)};
        if (auto remove = std::get_if<Delete>(&value)) return {TRANSIT_QUERY_DELETE, remove->key, false, 0};
        return {std::holds_alternative<Rows>(value) ? TRANSIT_QUERY_ROWS : std::holds_alternative<Advance>(value) ? TRANSIT_QUERY_ADVANCE : TRANSIT_QUERY_INITIALIZE, 0, false, 0};
    }
    QueryMessage from_wire(const transit_query_message &value) const override {
        if (value.tag == TRANSIT_QUERY_INSERT) return Insert{value.key, value.has_value ? std::optional<int64_t>(value.value) : std::nullopt};
        if (value.tag == TRANSIT_QUERY_UPDATE) return Update{value.key, value.has_value ? std::optional<int64_t>(value.value) : std::nullopt};
        if (value.tag == TRANSIT_QUERY_DELETE) return Delete{value.key};
        if (value.tag == TRANSIT_QUERY_ADVANCE) return Advance{};
        if (value.tag == TRANSIT_QUERY_ROWS) return Rows{}; return Initialize{};
    }
};
inline Bytes key(const std::string &s) {return {s.begin(),s.end()};}
inline void require(bool valid) {if (!valid) throw failure(TRANSIT_SDK_HANDLER_ERROR,"example-message");}
inline bool from_peer(const Turn &turn,const Binding &peer) {
    return turn.input().origin.kind==TRANSIT_ORIGIN_ACTOR && turn.input().origin.pid==peer.pid();
}

class Counter {
    Binding requester_;
public:
    explicit Counter(Binding requester):requester_(std::move(requester)){}
    void handle(Turn &turn) const {
        const auto message=CounterCodec().decode(turn.input().body);
        const auto stored=turn.get(key("total"));
        const auto total=stored ? U64Codec().decode(*stored) : 0;
        if (turn.input().kind==TRANSIT_STATION_CAST && std::holds_alternative<Add>(message)) {
            const auto amount=std::get<Add>(message).value;
            require(amount<=UINT64_MAX-total);
            turn.put(key("total"),U64Codec().encode(total+amount));
        } else {
            require(turn.input().kind==TRANSIT_STATION_CALL && std::holds_alternative<Read>(message) && from_peer(turn,requester_));
            turn.reply(requester_,TotalCodec().encode(Total{total}));
        }
    }
};
class Requester {
    Binding counter_;
public:
    explicit Requester(Binding counter):counter_(std::move(counter)){}
    void handle(Turn &turn) const {
        const auto message=RequesterCodec().decode(turn.input().body);
        const auto saved=turn.get(key("request"));
        if (turn.input().kind==TRANSIT_STATION_CAST && std::holds_alternative<Start>(message)) {
            require(!saved);
            const auto id=turn.call(counter_,CounterCodec().encode(Read{}));
            turn.put(key("request"),U64Codec().encode(id));
        } else {
            require(turn.input().kind==TRANSIT_STATION_REPLY && std::holds_alternative<Total>(message) && from_peer(turn,counter_));
            require(saved && U64Codec().decode(*saved)==turn.input().correlation);
            turn.put(key("observed"),U64Codec().encode(std::get<Total>(message).value));
        }
    }
};
class TableService {
    std::string table_;
public:
    explicit TableService(const Binding &binding) {
        table_='"';for (char c:binding.table_name()) {if(c=='"') table_+='"';table_+=c;}table_+='"';
    }
    void handle(Turn &turn) const {
        require(turn.input().kind==TRANSIT_STATION_CAST);
        const auto message=QueryCodec().decode(turn.input().body);
        const auto parameter=[](int64_t n)->TableParameter {return std::make_pair(logical::Type::scalar(TRANSIT_LOGICAL_INT64),logical::Atom::signed_integer(n));};
        const auto nullable=[&](const std::optional<int64_t> &n)->TableParameter {return n ? parameter(*n) : std::nullopt;};
        if (const auto *insert=std::get_if<Insert>(&message))
            turn.table("INSERT INTO "+table_+" (id,value) VALUES ($1,$2)",{parameter(insert->key),nullable(insert->value)});
        else if (const auto *update=std::get_if<Update>(&message))
            turn.table("UPDATE "+table_+" SET value=$2 WHERE id=$1",{parameter(update->key),nullable(update->value)});
        else if (const auto *remove=std::get_if<Delete>(&message))
            turn.table("DELETE FROM "+table_+" WHERE id=$1",{parameter(remove->key)});
        else require(false);
    }
};
}
