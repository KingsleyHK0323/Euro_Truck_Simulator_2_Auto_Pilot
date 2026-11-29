// Edited by: OpenAI-Codex_resume_native
// Edited by: OpenAI-Codex_Responsible: Source_Code
#include "ets2ap/plugin/neutralization_interlock.h"

#include <atomic>
#include <cstdint>

namespace {
namespace guard = ets2ap::plugin::neutralization_interlock;

// This fixture models an interleaving; it is not a real InputPlugin execution.
struct FakeAtomic {
    std::uint64_t value{};
    [[nodiscard]] constexpr std::uint64_t load(std::memory_order) const noexcept { return value; }
    constexpr void store(std::uint64_t next, std::memory_order) noexcept { value = next; }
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

// Demonstrates why recording the epoch only after reading an old packet is unsafe.
constexpr bool LateEpochCanMislabelOldPacket() {
    FakeAtomic state{};
    const int old_packet = 91;
    if (!guard::Enter(state)) return false;
    guard::Invalidate(state);
    guard::Leave(state);
    const auto late_epoch = guard::Read(state);
    return old_packet == 91 && guard::StillIdle(state, late_epoch);
}

// The same interleaving must reject a snapshot taken before reading the packet.
constexpr bool EarlyEpochRejectsOldPacketAfterNeutralization() {
    FakeAtomic state{};
    const auto early_epoch = guard::Read(state);
    const int old_packet = 91;
    if (!guard::Enter(state)) return false;
    guard::Invalidate(state);
    guard::Leave(state);
    return old_packet == 91 && !guard::StillIdle(state, early_epoch);
}

constexpr bool EarlyEpochAcceptsUnchangedIdleState() {
    FakeAtomic state{};
    const auto early_epoch = guard::Read(state);
    const int packet = 91;
    return packet == 91 && guard::StillIdle(state, early_epoch);
}

static_assert(LateEpochCanMislabelOldPacket());
static_assert(EarlyEpochRejectsOldPacketAfterNeutralization());
static_assert(EarlyEpochAcceptsUnchangedIdleState());
} // namespace
