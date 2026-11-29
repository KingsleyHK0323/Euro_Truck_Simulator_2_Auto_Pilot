// Edited by: OpenAI-Codex_resume_native
// Edited by: OpenAI-Codex_Responsible: Source_Code
#include "ets2ap/plugin/neutralization_interlock.h"

#include <atomic>
#include <cstdint>

namespace {
namespace guard = ets2ap::plugin::neutralization_interlock;

struct ReadOnlyFakeAtomic {
    std::uint64_t value{};
    [[nodiscard]] constexpr std::uint64_t load(std::memory_order) const noexcept { return value; }
};

constexpr auto kReservedIdle = guard::kMaxEpoch << guard::kPendingBits;
static_assert(!guard::IsIdle(kReservedIdle));
static_assert(!guard::StillIdle(ReadOnlyFakeAtomic{kReservedIdle}, kReservedIdle));
static_assert(guard::IsIdle(0));
static_assert(guard::IsIdle((guard::kMaxEpoch - 1) << guard::kPendingBits));
} // namespace
