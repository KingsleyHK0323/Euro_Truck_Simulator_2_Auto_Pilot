// Edited by: OpenAI-Codex_resume_native
// Edited by: OpenAI-Codex_Responsible: Source_Code
#include "ets2ap/plugin/neutralization_interlock.h"

#include <atomic>
#include <cstdint>
#include <type_traits>

namespace {
namespace guard = ets2ap::plugin::neutralization_interlock;

struct FakeAtomic {
    std::uint64_t value{};
    [[nodiscard]] constexpr std::uint64_t load(std::memory_order) const noexcept { return value; }
    constexpr void store(std::uint64_t next, std::memory_order) noexcept { value = next; }
    constexpr std::uint64_t exchange(std::uint64_t next, std::memory_order) noexcept {
        const auto previous = value;
        value = next;
        return previous;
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

// These are counterexamples, not guarantees: raw Leave lacks token ownership.
constexpr bool UnmatchedLeaveCanConsumeAnotherOperationsEntry() {
    FakeAtomic state{};
    if (!guard::Enter(state)) return false; // Another operation is still active.
    guard::Leave(state); // An unmatched caller consumes its count.
    return guard::IsIdle(guard::Read(state));
}

constexpr bool DuplicateLeaveCanConsumeAnotherOperationsEntry() {
    FakeAtomic state{};
    if (!guard::Enter(state) || !guard::Enter(state)) return false;
    guard::Leave(state); // One operation legitimately completes.
    guard::Leave(state); // The same operation completes again by mistake.
    return guard::IsIdle(guard::Read(state));
}

static_assert(UnmatchedLeaveCanConsumeAnotherOperationsEntry());
static_assert(DuplicateLeaveCanConsumeAnotherOperationsEntry());
} // namespace

namespace {
#ifdef ETS2AP_TICKET_RED_CONTROL
// Negative control: the raw counter cannot preserve the other active owner.
constexpr bool RawCounterMustNotConsumeAnotherActiveOwner() {
    FakeAtomic state{};
    if (!guard::Enter(state) || !guard::Enter(state)) return false;
    guard::Leave(state);
    guard::Leave(state); // Duplicate completion must not consume the other ticket.
    return !guard::IsIdle(guard::Read(state));
}
static_assert(RawCounterMustNotConsumeAnotherActiveOwner());
#else
using OwnedInterlock = guard::OwnedNeutralizationInterlock<FakeAtomic>;
using OwnedTicket = OwnedInterlock::Ticket;
using RealAtomicInterlock = guard::OwnedNeutralizationInterlock<>;
using RealAtomicTicket = RealAtomicInterlock::Ticket;

static_assert(!std::is_copy_constructible_v<OwnedInterlock>);
static_assert(!std::is_move_constructible_v<OwnedInterlock>);
static_assert(!std::is_copy_constructible_v<OwnedTicket>);
static_assert(!std::is_move_constructible_v<OwnedTicket>);
static_assert(!std::is_copy_assignable_v<OwnedTicket>);
static_assert(!std::is_move_assignable_v<OwnedTicket>);
static_assert(!std::is_constructible_v<OwnedTicket, OwnedInterlock&>);
static_assert(!std::is_constructible_v<OwnedInterlock, std::uint64_t>);
static_assert(!std::is_copy_constructible_v<RealAtomicInterlock>);
static_assert(!std::is_move_constructible_v<RealAtomicInterlock>);
static_assert(!std::is_copy_constructible_v<RealAtomicTicket>);
static_assert(!std::is_move_constructible_v<RealAtomicTicket>);

template <typename T>
concept ExposesRawState = requires(T& value) { value.state_; };
static_assert(!ExposesRawState<OwnedInterlock>);

constexpr bool InitialStateIsIdle() {
    OwnedInterlock state;
    return state.IsIdle() && state.Snapshot() == 0 && !state.IsPermanentlyTripped();
}

constexpr bool TwoTicketsReleaseOnlyTheirOwnEntry() {
    OwnedInterlock state;
    auto first = state.Begin();
    auto second = state.Begin();
    if (!first.Acquired() || !second.Acquired() || state.IsIdle()) return false;
    if (!first.Complete() || state.IsIdle()) return false;
    if (!second.Complete()) return false;
    return state.IsIdle() && !state.IsPermanentlyTripped();
}

constexpr bool CompletingTwiceTripsBeforeAnotherEntryCanBeReleased() {
    OwnedInterlock state;
    auto first = state.Begin();
    auto second = state.Begin();
    if (!first.Complete() || first.Complete()) return false;
    if (!state.IsPermanentlyTripped() || second.Complete()) return false;
    return !state.IsIdle() && state.IsPermanentlyTripped();
}

constexpr bool UncompletedTicketDestructorTrips() {
    OwnedInterlock state;
    {
        auto pending = state.Begin();
        if (!pending.Acquired()) return false;
    }
    return state.IsPermanentlyTripped() && !state.IsIdle();
}

constexpr bool AbandoningOneTicketCannotReleaseAnother() {
    OwnedInterlock state;
    auto remaining = state.Begin();
    {
        auto abandoned = state.Begin();
        if (!remaining.Acquired() || !abandoned.Acquired()) return false;
    }
    if (!state.IsPermanentlyTripped() || remaining.Complete()) return false;
    return !state.IsIdle() && state.IsPermanentlyTripped();
}

constexpr bool TripCannotBeRecoveredByCompletingAnExistingTicket() {
    OwnedInterlock state;
    auto pending = state.Begin();
    state.ForceTrip();
    if (pending.Complete()) return false;
    auto blocked = state.Begin();
    return !blocked.Acquired() && state.IsPermanentlyTripped() && !state.IsIdle();
}

constexpr bool RepeatedNormalNeutralizationsAdvanceEpoch() {
    OwnedInterlock state;
    const auto initial = state.Snapshot();
    {
        auto first = state.Begin();
        if (!first.Complete()) return false;
    }
    const auto middle = state.Snapshot();
    {
        auto second = state.Begin();
        if (!second.Complete()) return false;
    }
    return initial != middle && middle != state.Snapshot() && state.IsIdle();
}

constexpr bool OldSnapshotCannotBecomeValidAgainAfterNeutralization() {
    OwnedInterlock state;
    const auto old_snapshot = state.Snapshot();
    {
        auto ticket = state.Begin();
        if (!ticket.Complete()) return false;
    }
    return !state.StillIdle(old_snapshot) && state.StillIdle(state.Snapshot());
}

template <std::uint64_t Initial>
struct SeededFakeAtomic {
    std::uint64_t value{Initial};
    [[nodiscard]] constexpr std::uint64_t load(std::memory_order) const noexcept { return value; }
    constexpr void store(std::uint64_t next, std::memory_order) noexcept { value = next; }
    constexpr std::uint64_t exchange(std::uint64_t next, std::memory_order) noexcept {
        const auto previous = value;
        value = next;
        return previous;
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

constexpr bool EpochExhaustionTripsRatherThanReusingAnEpoch() {
    using Boundary = guard::OwnedNeutralizationInterlock<
        SeededFakeAtomic<(guard::kMaxEpoch - 1) << guard::kPendingBits>>;
    Boundary state;
    if (!state.IsIdle()) return false;
    auto blocked = state.Begin();
    return !blocked.Acquired() && !state.IsIdle() && state.IsPermanentlyTripped();
}

constexpr bool PendingOverflowTripsRatherThanWrapping() {
    using Boundary = guard::OwnedNeutralizationInterlock<
        SeededFakeAtomic<(3ULL << guard::kPendingBits) | guard::kPendingMask>>;
    Boundary state;
    auto blocked = state.Begin();
    return !blocked.Acquired() && !state.IsIdle() && state.IsPermanentlyTripped();
}

constexpr bool ReservedEpochCannotBecomeIdle() {
    using Boundary = guard::OwnedNeutralizationInterlock<
        SeededFakeAtomic<guard::kMaxEpoch << guard::kPendingBits>>;
    Boundary state;
    if (state.IsIdle()) return false;
    auto blocked = state.Begin();
    return !blocked.Acquired() && state.IsPermanentlyTripped();
}

static_assert(InitialStateIsIdle());
static_assert(TwoTicketsReleaseOnlyTheirOwnEntry());
static_assert(CompletingTwiceTripsBeforeAnotherEntryCanBeReleased());
static_assert(UncompletedTicketDestructorTrips());
static_assert(AbandoningOneTicketCannotReleaseAnother());
static_assert(TripCannotBeRecoveredByCompletingAnExistingTicket());
static_assert(RepeatedNormalNeutralizationsAdvanceEpoch());
static_assert(OldSnapshotCannotBecomeValidAgainAfterNeutralization());
static_assert(EpochExhaustionTripsRatherThanReusingAnEpoch());
static_assert(PendingOverflowTripsRatherThanWrapping());
static_assert(ReservedEpochCannotBecomeIdle());
#endif
} // namespace

#ifndef ETS2AP_TICKET_RED_CONTROL
// Instantiates the real std::atomic wrapper without executing a test runner.
void CompileOnlyRealAtomicTicketUsage() {
    guard::OwnedNeutralizationInterlock<> state;
    auto ticket = state.Begin();
    if (ticket.Acquired()) (void)ticket.Complete();
}
#endif
