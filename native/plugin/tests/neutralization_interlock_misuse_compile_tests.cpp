// Edited by: OpenAI-Codex_resume_native
// Edited by: OpenAI-Codex_Responsible: Source_Code
#include "ets2ap/plugin/neutralization_interlock.h"

#include <atomic>
#include <cstdint>

namespace {
namespace guard = ets2ap::plugin::neutralization_interlock;

// Inserts a second operation immediately after Leave observed an empty count.
struct ConcurrentEnterAtomic {
    std::uint64_t value{};
    bool entered{};

    [[nodiscard]] constexpr std::uint64_t load(std::memory_order) const noexcept {
        return value;
    }
    constexpr void InjectEnter() noexcept {
        if (!entered) {
            value = (1ULL << guard::kPendingBits) | 1ULL;
            entered = true;
        }
    }
    constexpr void store(std::uint64_t desired, std::memory_order) noexcept {
        InjectEnter();
        value = desired;
    }
    constexpr bool compare_exchange_weak(std::uint64_t& expected, std::uint64_t desired,
                                         std::memory_order, std::memory_order) noexcept {
        InjectEnter();
        if (value == expected) {
            value = desired;
            return true;
        }
        expected = value;
        return false;
    }
};

constexpr bool UnmatchedLeaveRacingNewEntryPermanentlyTrips() {
    ConcurrentEnterAtomic state{};
    guard::Leave(state);
    return state.entered && state.value == guard::kPermanent;
}

static_assert(UnmatchedLeaveRacingNewEntryPermanentlyTrips());
} // namespace
