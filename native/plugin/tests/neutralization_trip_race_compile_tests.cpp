// Edited by: OpenAI-Codex_resume_native
// Edited by: OpenAI-Codex_Responsible: Source_Code
#include "ets2ap/plugin/neutralization_interlock.h"

#include <atomic>
#include <cstdint>

namespace {
namespace guard = ets2ap::plugin::neutralization_interlock;

// Simulates a permanent Trip after the caller's load and before its first CAS.
struct TripBeforeCasAtomic {
    std::uint64_t value{};
    bool injected{};
    [[nodiscard]] constexpr std::uint64_t load(std::memory_order) const noexcept { return value; }
    constexpr void store(std::uint64_t desired, std::memory_order) noexcept { value = desired; }
    constexpr bool compare_exchange_weak(std::uint64_t& expected, std::uint64_t desired,
                                         std::memory_order, std::memory_order) noexcept {
        if (!injected) {
            injected = true;
            value = guard::kPermanent;
        }
        if (value == expected) {
            value = desired;
            return true;
        }
        expected = value;
        return false;
    }
};

constexpr bool EnterCannotUndoConcurrentTrip() {
    TripBeforeCasAtomic state{};
    return !guard::Enter(state) && state.injected && state.value == guard::kPermanent;
}

constexpr bool InvalidateCannotUndoConcurrentTrip() {
    TripBeforeCasAtomic state{};
    guard::Invalidate(state);
    return state.injected && state.value == guard::kPermanent;
}

constexpr bool LeaveCannotUndoConcurrentTrip() {
    TripBeforeCasAtomic state{(1ULL << guard::kPendingBits) | 1ULL};
    guard::Leave(state);
    return state.injected && state.value == guard::kPermanent;
}

static_assert(EnterCannotUndoConcurrentTrip());
static_assert(InvalidateCannotUndoConcurrentTrip());
static_assert(LeaveCannotUndoConcurrentTrip());
} // namespace
