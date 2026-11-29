#include <transit/station.hpp>
#include <transit/unified_query.hpp>
#include <cassert>
using namespace transit::sdk;
using namespace transit::sdk::station;
static_assert(!std::is_copy_constructible_v<Behavior>);
static_assert(!std::is_copy_constructible_v<Replay>);
static_assert(std::is_copy_constructible_v<Binding>);
static_assert(std::is_copy_constructible_v<CaptureRequest>);
static_assert(std::is_copy_constructible_v<Turn>);
static_assert(!std::is_copy_constructible_v<unified::Client>);
static_assert(!std::is_copy_constructible_v<unified::Prepared>);
static_assert(std::is_move_constructible_v<unified::Page>);
static_assert(!std::is_copy_constructible_v<catalog::Client>);
static_assert(!std::is_copy_constructible_v<catalog::Compiled>);
static_assert(!std::is_copy_constructible_v<catalog::SnapshotAcquisition>);
static_assert(std::is_move_constructible_v<catalog::SnapshotAcquisition>);
int main() {
    auto descriptor = logical::Type::structure({{"value", logical::Type::scalar(TRANSIT_LOGICAL_INT128), true, false}});
    assert(logical::Type::decode(descriptor.encode()).fields()[0].type.kind() == TRANSIT_LOGICAL_INT128);
    auto nested =
        logical::Cell::list({logical::Cell::atom(logical::Atom::unsigned_integer(UINT64_MAX)), logical::Cell::null()});
    assert(logical::Cell::decode(nested.encode()).children().size() == 2);
    auto rejects = [](auto work) {
        bool failed = false;
        try {
            work();
        } catch (const Error &) {
            failed = true;
        }
        assert(failed);
    };
    const Bytes empty_object = {'{', '}'};
    rejects([&] { Binding::restore(empty_object); });
    rejects([&] { Capture::restore(empty_object); });
    rejects([&] { CaptureRequest::restore(empty_object); });
    unified::Plan plan{{0, 1, 2, 3},
                       unified::Compare{0, Comparison::Eq, logical::Atom::signed_integer(7)},
                       Aggregate::Rows,
                       UINT64_MAX,
                       {}};
    const QueryPlan frozen(plan);
    plan.projection.clear();
    plan.limit = 0;
    const unified::detail::PlanView view(frozen.value());
    assert(view.value.projection_count == 4 && view.value.limit == UINT64_MAX && view.value.column == 0);
}
