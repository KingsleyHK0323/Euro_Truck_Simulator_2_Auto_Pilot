// Edited by: OpenAI-Codex_resume_native
// Edited by: OpenAI-Codex_Responsible: Source_Code
#include "ets2ap/plugin/neutralization_interlock.h"

#include <atomic>
#include <cstdint>

namespace {
namespace guard = ets2ap::plugin::neutralization_interlock;

// Sequentially models atomic operations; it does not execute real threads.
struct FakeAtomic {
    std::uint64_t value{};

    [[nodiscard]] constexpr std::uint64_t load(std::memory_order) const noexcept {
        return value;
    }
    constexpr void store(std::uint64_t desired, std::memory_order) noexcept {
        value = desired;
    }
    constexpr bool compare_exchange_weak(std::uint64_t& expected, std::uint64_t desired,
                                         std::memory_order, std::memory_order) noexcept {
        if (value == expected) {
            value = desired;
            return true;
        }
        expected = value;
        return false;
    }
};

constexpr bool EnterBlocksAndInvalidatesOldFrame() {
    FakeAtomic state{};
    const auto old_frame = guard::Read(state);
    return guard::Enter(state) && !guard::IsIdle(guard::Read(state)) &&
        !guard::StillIdle(state, old_frame);
}

constexpr bool CompletedNeutralizationCannotRestoreOldFrame() {
    FakeAtomic state{};
    const auto old_frame = guard::Read(state);
    if (!guard::Enter(state)) return false;
    guard::Invalidate(state);
    guard::Leave(state);
    return guard::IsIdle(guard::Read(state)) && !guard::StillIdle(state, old_frame);
}

constexpr bool ConcurrentNeutralizationsBothMustFinish() {
    FakeAtomic state{};
    if (!guard::Enter(state) || !guard::Enter(state)) return false;
    guard::Leave(state);
    if (guard::IsIdle(guard::Read(state))) return false;
    guard::Leave(state);
    return guard::IsIdle(guard::Read(state));
}

constexpr bool ExtraLeavePermanentlyTrips() {
    FakeAtomic state{};
    guard::Leave(state);
    return guard::Read(state) == guard::kPermanent && !guard::Enter(state);
}

constexpr bool FullPendingCountPermanentlyTrips() {
    FakeAtomic state{guard::kPendingMask};
    if (guard::Enter(state)) return false;
    guard::Leave(state);
    return guard::Read(state) == guard::kPermanent;
}

constexpr bool ExhaustedEpochPermanentlyTripsOnEntry() {
    FakeAtomic state{(guard::kMaxEpoch - 1) << guard::kPendingBits};
    if (guard::Enter(state)) return false;
    guard::Leave(state);
    return guard::Read(state) == guard::kPermanent;
}

constexpr bool ExhaustedEpochPermanentlyTripsOnInvalidation() {
    FakeAtomic state{(guard::kMaxEpoch - 1) << guard::kPendingBits};
    guard::Invalidate(state);
    return guard::Read(state) == guard::kPermanent && !guard::Enter(state);
}

constexpr bool TripCannotBeClearedByOutstandingLeave() {
    FakeAtomic state{};
    if (!guard::Enter(state)) return false;
    guard::Trip(state);
    guard::Leave(state);
    return guard::Read(state) == guard::kPermanent;
}

constexpr bool InvalidationPreservesOtherPendingOperations() {
    FakeAtomic state{};
    if (!guard::Enter(state) || !guard::Enter(state)) return false;
    guard::Invalidate(state);
    guard::Leave(state);
    if (guard::IsIdle(guard::Read(state))) return false;
    guard::Leave(state);
    return guard::IsIdle(guard::Read(state));
}

static_assert(EnterBlocksAndInvalidatesOldFrame());
static_assert(CompletedNeutralizationCannotRestoreOldFrame());
static_assert(ConcurrentNeutralizationsBothMustFinish());
static_assert(ExtraLeavePermanentlyTrips());
static_assert(FullPendingCountPermanentlyTrips());
static_assert(ExhaustedEpochPermanentlyTripsOnEntry());
static_assert(ExhaustedEpochPermanentlyTripsOnInvalidation());
static_assert(TripCannotBeClearedByOutstandingLeave());
static_assert(InvalidationPreservesOtherPendingOperations());
} // namespace
