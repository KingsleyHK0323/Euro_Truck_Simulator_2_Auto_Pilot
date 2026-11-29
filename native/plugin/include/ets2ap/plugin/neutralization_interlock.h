// Edited by: OpenAI-Codex_resume_native
// Edited by: OpenAI-Codex_Responsible: Source_Code
#pragma once

#include <atomic>
#include <cstdint>
#include <limits>

namespace ets2ap::plugin::neutralization_interlock {

// One atomic word prevents a completed neutralization from looking unchanged.
// The low bits count pending operations; the upper bits are a non-repeating epoch.
inline constexpr std::uint64_t kPendingBits = 16;
inline constexpr std::uint64_t kPendingMask = (1ULL << kPendingBits) - 1;
inline constexpr std::uint64_t kPermanent = std::numeric_limits<std::uint64_t>::max();
inline constexpr std::uint64_t kMaxEpoch = kPermanent >> kPendingBits;

[[nodiscard]] constexpr bool IsIdle(std::uint64_t value) noexcept {
    if ((value >> kPendingBits) == kMaxEpoch) return false;
    return value != kPermanent && (value & kPendingMask) == 0;
}

template <typename Atomic>
[[nodiscard]] constexpr std::uint64_t Read(const Atomic& state) noexcept {
    return state.load(std::memory_order_seq_cst);
}

template <typename Atomic>
[[nodiscard]] constexpr bool StillIdle(const Atomic& state, std::uint64_t observed) noexcept {
    return IsIdle(observed) && Read(state) == observed;
}

template <typename Atomic>
constexpr void Trip(Atomic& state) noexcept {
    state.store(kPermanent, std::memory_order_seq_cst);
}

// Raw count operations cannot identify ownership: an extra Leave can consume
// another operation's pending count. Production must hide the state and use
// independently reviewed, noncopyable, exactly-once ownership before wiring.
// A successful entry must be paired with exactly one successful completion.
// Saturation is permanent: a wrapped epoch or pending count cannot re-enable output.
template <typename Atomic>
[[nodiscard]] constexpr bool Enter(Atomic& state) noexcept {
    auto current = Read(state);
    for (;;) {
        if (current == kPermanent) return false;
        const auto pending = current & kPendingMask;
        const auto epoch = current >> kPendingBits;
        const bool exhausted = pending == kPendingMask || epoch >= kMaxEpoch - 1;
        const auto next = exhausted ? kPermanent
            : ((epoch + 1) << kPendingBits) | (pending + 1);
        if (state.compare_exchange_weak(current, next,
                std::memory_order_seq_cst, std::memory_order_seq_cst)) return !exhausted;
    }
}

template <typename Atomic>
constexpr void Invalidate(Atomic& state) noexcept {
    auto current = Read(state);
    for (;;) {
        if (current == kPermanent) return;
        const auto epoch = current >> kPendingBits;
        const auto next = epoch >= kMaxEpoch - 1 ? kPermanent
            : ((epoch + 1) << kPendingBits) | (current & kPendingMask);
        if (state.compare_exchange_weak(current, next,
                std::memory_order_seq_cst, std::memory_order_seq_cst)) return;
    }
}

template <typename Atomic>
constexpr void Leave(Atomic& state) noexcept {
    auto current = Read(state);
    for (;;) {
        if (current == kPermanent) return;
        if ((current & kPendingMask) == 0) {
            Trip(state);
            return;
        }
        const auto next = (current & kPendingMask) == 0 ? kPermanent : current - 1;
        if (state.compare_exchange_weak(current, next,
                std::memory_order_seq_cst, std::memory_order_seq_cst)) return;
    }
}

} // namespace ets2ap::plugin::neutralization_interlock

namespace ets2ap::plugin::neutralization_interlock {

// Isolated ownership model only. The owner must outlive its tickets, and ticket
// destruction must not race another access to the same ticket. Completion must
// be called only after the actual neutral output operation has succeeded.
template <typename Atomic = std::atomic<std::uint64_t>>
class OwnedNeutralizationInterlock {
public:
    class Ticket {
    public:
        Ticket(const Ticket&) = delete;
        Ticket& operator=(const Ticket&) = delete;
        Ticket(Ticket&&) = delete;
        Ticket& operator=(Ticket&&) = delete;

        constexpr ~Ticket() noexcept {
            if (active_.exchange(0, std::memory_order_seq_cst) == 1) owner_->ForceTrip();
        }

        // This identifies ticket ownership, not current gate health.
        [[nodiscard]] constexpr bool Acquired() const noexcept {
            return active_.load(std::memory_order_seq_cst) == 1;
        }

        // Call only after neutralization succeeded; this method cannot prove it.
        [[nodiscard]] constexpr bool Complete() noexcept {
            if (active_.exchange(0, std::memory_order_seq_cst) != 1) {
                owner_->ForceTrip();
                return false;
            }
            Leave(owner_->state_);
            return !owner_->IsPermanentlyTripped();
        }

    private:
        friend class OwnedNeutralizationInterlock;
        explicit constexpr Ticket(OwnedNeutralizationInterlock& owner) noexcept : owner_(&owner) {
            active_.store(Enter(owner_->state_) ? 1 : 0, std::memory_order_seq_cst);
        }

        OwnedNeutralizationInterlock* owner_;
        Atomic active_{};
    };

    constexpr OwnedNeutralizationInterlock() noexcept = default;
    OwnedNeutralizationInterlock(const OwnedNeutralizationInterlock&) = delete;
    OwnedNeutralizationInterlock& operator=(const OwnedNeutralizationInterlock&) = delete;
    OwnedNeutralizationInterlock(OwnedNeutralizationInterlock&&) = delete;
    OwnedNeutralizationInterlock& operator=(OwnedNeutralizationInterlock&&) = delete;

    [[nodiscard]] constexpr Ticket Begin() noexcept { return Ticket(*this); }
    [[nodiscard]] constexpr std::uint64_t Snapshot() const noexcept { return Read(state_); }
    [[nodiscard]] constexpr bool StillIdle(std::uint64_t observed) const noexcept {
        return neutralization_interlock::StillIdle(state_, observed);
    }
    [[nodiscard]] constexpr bool IsIdle() const noexcept {
        return neutralization_interlock::IsIdle(Snapshot());
    }
    [[nodiscard]] constexpr bool IsPermanentlyTripped() const noexcept {
        return Snapshot() == kPermanent;
    }
    constexpr void InvalidateFrame() noexcept { Invalidate(state_); }
    constexpr void ForceTrip() noexcept { Trip(state_); }

private:
    Atomic state_{};
};

} // namespace ets2ap::plugin::neutralization_interlock
