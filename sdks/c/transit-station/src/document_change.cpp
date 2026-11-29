#include "document_change.hpp"
#include <iomanip>
#include <locale>
#include <sstream>
#include <cmath>

namespace transit::sdk::station_detail {
using namespace catalog_detail;

std::string document_id(transit_document_id id) {
    require(std::any_of(std::begin(id.bytes), std::end(id.bytes), [](uint8_t b) { return b != 0; }),
            "document-identity");
    return hex(Bytes(std::begin(id.bytes), std::end(id.bytes)));
}
namespace {
Json dot(const transit_document_dot &v) {
    return Json::object({{"replica", Json::string(hex(Bytes(std::begin(v.replica.bytes), std::end(v.replica.bytes))))},
                         {"sequence", catalog_detail::wide(v.sequence, true)},
                         {"ordinal", Json::integer(v.ordinal)}});
}
struct Budget {
    size_t remaining;
    void use(size_t n) {
        require(n <= remaining, "document-change-budget");
        remaining -= n;
    }
    std::string string(transit_sdk_bytes data) {
        use(data.size);
        const auto v = copy(data, 65536);
        return std::string(v.begin(), v.end());
    }
    Json binary(transit_sdk_bytes data) {
        use(data.size);
        return binary_value(data);
    }
};
Json scalar(const transit_document_scalar &v, Budget &budget) {
    switch (v.kind) {
    case TRANSIT_DOC_NULL:
        return tag("null_value");
    case TRANSIT_DOC_MAP:
        return tag("map");
    case TRANSIT_DOC_LIST:
        return tag("list");
    case TRANSIT_DOC_TEXT:
        return tag("text");
    case TRANSIT_DOC_BOOL:
        return tag("boolean", Json::boolean(v.as.boolean));
    case TRANSIT_DOC_SIGNED:
        return tag("signed", Json::string(std::to_string(v.as.signed_value)));
    case TRANSIT_DOC_UNSIGNED:
        return tag("unsigned", catalog_detail::wide(v.as.unsigned_value, true));
    case TRANSIT_DOC_STRING:
        return tag("string", Json::string(budget.string(v.as.bytes)));
    case TRANSIT_DOC_BINARY:
        return tag("binary", budget.binary(v.as.bytes));
    case TRANSIT_DOC_FLOAT: {
        require(std::isfinite(v.as.real), "document-float");
        // max_digits10 preserves the application double through JSON decoding.
        std::ostringstream stream;
        stream.imbue(std::locale::classic());
        stream << std::setprecision(std::numeric_limits<double>::max_digits10) << v.as.real;
        return tag("float", logical_detail::JsonParser(stream.str(), 64).parse());
    }
    }
    fail(TRANSIT_SDK_INVALID_ARGUMENT, "document-scalar");
}
Json edit(const transit_document_edit &v, Budget &budget) {
    require(v.observed || !v.observed_count, "document-observed");
    Json observed = Json::array();
    for (size_t i = 0; i < v.observed_count; ++i) {
        budget.use(1);
        observed.items.push_back(dot(v.observed[i]));
    }
    Json sequence;
    std::string field;
    switch (v.kind) {
    case TRANSIT_DOC_FIELD:
        field = budget.string(v.as.field);
        break;
    case TRANSIT_DOC_INSERT:
        require(v.value && !v.observed_count, "document-insert");
        sequence = tag(
            "insert", Json::object({{"span", dot(v.as.insert.anchor)}, {"offset", Json::integer(v.as.insert.offset)}}));
        break;
    case TRANSIT_DOC_SET:
        require(v.value, "document-set");
        sequence = tag("set", dot(v.as.element));
        break;
    case TRANSIT_DOC_ERASE:
        require(!v.value && !v.observed_count && v.as.erase.start < v.as.erase.end, "document-erase");
        sequence = tag("erase", Json::object({{"span", dot(v.as.erase.span)},
                                              {"start", Json::integer(v.as.erase.start)},
                                              {"end", Json::integer(v.as.erase.end)}}));
        break;
    default:
        fail(TRANSIT_SDK_INVALID_ARGUMENT, "document-edit");
    }
    return Json::object({{"object", dot(v.object)},
                         {"field", Json::string(field)},
                         {"sequence", sequence},
                         {"observed", observed},
                         {"value", v.value ? scalar(*v.value, budget) : Json{}}});
}
Json request(transit_document_basis basis, Json change) {
    return Json::object({{"definition", Json::string(STATION_ABI_DEFINITION)},
                         {"document", Json::string(document_id(basis.document))},
                         {"merge_epoch", catalog_detail::wide(basis.merge_epoch)},
                         {"base_revision", catalog_detail::wide(basis.base_revision, true)},
                         {"change", std::move(change)},
                         {"byte_limit", small(basis.byte_limit)}});
}
Budget budget_for(transit_document_basis basis) {
    require(basis.byte_limit && basis.byte_limit <= 65536, "document-change-byte-limit");
    return {basis.byte_limit};
}
} // namespace
Json document_change(transit_document_basis basis, const transit_document_causal &v) {
    auto budget = budget_for(basis);
    require(v.edits && v.edit_count, "document-causal-edits");
    budget.use(v.edit_count);
    Json edits = Json::array();
    for (size_t i = 0; i < v.edit_count; ++i)
        edits.items.push_back(edit(v.edits[i], budget));
    return request(basis, tag("causal", Json::object({{"replica", Json::string(document_id(v.replica))},
                                                      {"sequence", catalog_detail::wide(v.sequence)},
                                                      {"edits", std::move(edits)}})));
}
Json document_change(transit_document_basis basis, const transit_document_ordered &v) {
    auto budget = budget_for(basis);
    require((v.path || !v.path_count) && (v.parts || !v.part_count) && v.nodes && v.node_count, "document-ordered");
    budget.use(v.path_count);
    budget.use(v.part_count);
    budget.use(v.node_count);
    Json path = Json::array(), parts = Json::array(), nodes = Json::array();
    for (size_t i = 0; i < v.path_count; ++i)
        path.items.push_back(Json::integer(v.path[i]));
    for (size_t i = 0; i < v.part_count; ++i)
        parts.items.push_back(Json::object(
            {{"id", catalog_detail::wide(v.parts[i].id)}, {"content", budget.binary(v.parts[i].content)}}));
    constexpr const char *kinds[] = {
        "map",     "list",       "element",  "attribute", "string",  "binary",
        "number",  "boolean",    "signed",   "unsigned",  "float",   "null_value",
        "missing", "type_error", "conflict", "text",      "comment", "processing_instruction"};
    for (size_t i = 0; i < v.node_count; ++i) {
        const auto &n = v.nodes[i];
        require(size_t(n.kind) < std::size(kinds), "document-node-kind");
        Json span;
        if (n.span)
            span = Json::object({{"part", catalog_detail::wide(n.span->part)},
                                 {"start", catalog_detail::wide(n.span->start, true)},
                                 {"end", catalog_detail::wide(n.span->end, true)}});
        nodes.items.push_back(Json::object({{"depth", Json::integer(n.depth)},
                                            {"kind", Json::string(kinds[n.kind])},
                                            {"name", Json::string(budget.string(n.name))},
                                            {"value", budget.binary(n.value)},
                                            {"span", span}}));
    }
    return request(
        basis,
        tag("ordered",
            Json::object({{"path", std::move(path)}, {"parts", std::move(parts)}, {"nodes", std::move(nodes)}})));
}
} // namespace transit::sdk::station_detail
