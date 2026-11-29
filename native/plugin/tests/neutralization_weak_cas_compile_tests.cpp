// Edited by: OpenAI-Codex_resume_native
// Edited by: OpenAI-Codex_Responsible: Source_Code
#include "ets2ap/plugin/neutralization_interlock.h"

#include <atomic>
#include <cstdint>

namespace {
namespace guard = ets2ap::plugin::neutralization_interlock;

// Deterministically models a weak-CAS failure or one intervening atomic update.
struct InterleavedAtomic {
    std::uint64_t value{};
    int spurious_failures{};
    int intervening_update{}; // 1: Enter; 2: Leave.

    [[nodiscard]] constexpr std::uint64_t load(std::memory_order) const noexcept { return value; }
    constexpr void store(std::uint64_t desired, std::memory_order) noexcept { value = desired; }
    constexpr bool compare_exchange_weak(std::uint64_t& expected, std::uint64_t desired,
                                         std::memory_order, std::memory_order) noexcept {
        if (intervening_update == 1) {
            intervening_update = 0;
            const auto epoch = value >> guard::kPendingBits;
            const auto pending = value & guard::kPendingMask;
            value = ((epoch + 1) << guard::kPendingBits) | (pending + 1);
        } else if (intervening_update == 2) {
            intervening_update = 0;
            --value;
        }
        if (value != expected) {
            expected = value;
            return false;
        }
        if (spurious_failures > 0) {
            --spurious_failures;
            return false;
        }
        value = desired;
        return true;
    }
};

constexpr bool EnterRetriesSpuriousFailure() {
    InterleavedAtomic state{0, 1, 0};
    return guard::Enter(state) && state.value == ((1ULL << guard::kPendingBits) | 1ULL);
}

constexpr bool EnterPreservesInterveningEnter() {
    InterleavedAtomic state{0, 0, 1};
    if (!guard::Enter(state)) return false;
    if (state.value != ((2ULL << guard::kPendingBits) | 2ULL)) return false;
    guard::Leave(state);
    return !guard::IsIdle(state.value);
}

constexpr bool LeavePreservesInterveningEnter() {
    InterleavedAtomic state{(3ULL << guard::kPendingBits) | 1ULL, 0, 1};
    guard::Leave(state);
    return state.value == ((4ULL << guard::kPendingBits) | 1ULL) && !guard::IsIdle(state.value);
}

constexpr bool InvalidatePreservesInterveningLeave() {
    InterleavedAtomic state{(5ULL << guard::kPendingBits) | 2ULL, 0, 2};
    guard::Invalidate(state);
    return state.value == ((6ULL << guard::kPendingBits) | 1ULL) && !guard::IsIdle(state.value);
}

constexpr bool SaturationRetriesSpuriousFailure() {
    InterleavedAtomic state{guard::kPendingMask, 1, 0};
    return !guard::Enter(state) && state.value == guard::kPermanent;
}

static_assert(EnterRetriesSpuriousFailure());
static_assert(EnterPreservesInterveningEnter());
static_assert(LeavePreservesInterveningEnter());
static_assert(InvalidatePreservesInterveningLeave());
static_assert(SaturationRetriesSpuriousFailure());
} // namespace
