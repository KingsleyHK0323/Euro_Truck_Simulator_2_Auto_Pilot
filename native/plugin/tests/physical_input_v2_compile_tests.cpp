// Edited by: OpenAI-Codex_native_safety
#include <array>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <span>
#include <string_view>
#include <type_traits>

#if __has_include("ets2ap/plugin/physical_input_v2.h")
#include "ets2ap/plugin/physical_input_v2.h"
#else
// The missing implementation rejects all frames; positive contract assertions
// must fail until the real implementation is present.
namespace ets2ap::plugin {
struct PhysicalInputV2Report {
    std::uint64_t sequence{};
    std::uint64_t observed_qpc_ns{};
    bool raw_input_available{};
    bool manual_input_active{true};
};
struct PhysicalInputV2Observation {
    bool available{};
    bool manual_input_active{true};
};
constexpr bool DecodePhysicalInputV2Frame(std::span<const std::byte>,
    std::uint64_t, std::uint64_t, std::uint64_t, bool,
    PhysicalInputV2Report& out) noexcept {
    out = {};
    return false;
}
class PhysicalInputV2State {
public:
    constexpr void BeginConnection() noexcept {}
    constexpr void Disconnect() noexcept {}
    constexpr bool Update(std::span<const std::byte>, std::uint64_t, bool) noexcept {
        return false;
    }
    constexpr PhysicalInputV2Observation Snapshot(std::uint64_t, bool) noexcept {
        return {};
    }
};
} // namespace ets2ap::plugin
#endif

namespace {
using ets2ap::plugin::DecodePhysicalInputV2Frame;
using ets2ap::plugin::PhysicalInputV2Report;
using ets2ap::plugin::PhysicalInputV2State;

#if defined(ETS2AP_TEST_UNSAFE_CONNECTION_BOUNDARY)
// This deliberately unsafe substitute exists only to demonstrate RED.
class ConnectionBoundPhysicalInputV2State {
public:
    constexpr bool BeginConnection(std::uint64_t, bool, bool) noexcept { return true; }
    constexpr bool Update(std::span<const std::byte>, std::uint64_t, bool) noexcept {
        return true;
    }
    constexpr ets2ap::plugin::PhysicalInputV2Observation Snapshot(
        std::uint64_t, bool) noexcept { return {true, false}; }
};
#else
using ets2ap::plugin::ConnectionBoundPhysicalInputV2State;
#endif

using Frame = std::array<std::byte, 32>;
constexpr std::uint64_t kObservation = 1'000'000'000ULL;
constexpr std::uint64_t kTimeout = 250'000'000ULL;

constexpr void PutLE(Frame& bytes, std::size_t offset, std::uint64_t value,
                     std::size_t count) noexcept {
    for (std::size_t index = 0; index < count; ++index) {
        bytes[offset + index] = static_cast<std::byte>((value >> (8 * index)) & 0xffU);
    }
}

constexpr Frame ValidFrame(std::uint16_t flags = 1, std::uint64_t sequence = 1,
                           std::uint64_t observed = kObservation) noexcept {
    Frame bytes{};
    bytes[0] = std::byte{'E'};
    bytes[1] = std::byte{'2'};
    bytes[2] = std::byte{'P'};
    bytes[3] = std::byte{'I'};
    PutLE(bytes, 4, 2, 2);
    PutLE(bytes, 6, flags, 2);
    PutLE(bytes, 8, 32, 4);
    PutLE(bytes, 12, sequence, 8);
    PutLE(bytes, 20, observed, 8);
    return bytes;
}

constexpr bool Accepts(Frame frame, std::uint64_t previous_sequence = 0,
                       std::uint64_t previous_observed = 0,
                       std::uint64_t now = kObservation, bool clock_verified = true) noexcept {
    PhysicalInputV2Report result{};
    return DecodePhysicalInputV2Frame(frame, previous_sequence, previous_observed,
                                      now, clock_verified, result);
}

constexpr bool RejectsAndClears(Frame frame) noexcept {
    PhysicalInputV2Report result{99, 100, true, false};
    const bool accepted = DecodePhysicalInputV2Frame(frame, 0, 0, kObservation,
                                                     true, result);
    return !accepted && result.sequence == 0 && result.observed_qpc_ns == 0 &&
           !result.raw_input_available && result.manual_input_active;
}

constexpr bool DecodesUnalignedLittleEndianFields() noexcept {
    constexpr std::uint64_t sequence = 0x0807060504030201ULL;
    constexpr std::uint64_t observed = 0x0102030405060708ULL;
    PhysicalInputV2Report result{};
    const auto bytes = ValidFrame(3, sequence, observed);
    return DecodePhysicalInputV2Frame(bytes, 0, 0, observed, true, result) &&
           result.sequence == sequence && result.observed_qpc_ns == observed &&
           result.raw_input_available && result.manual_input_active;
}

constexpr bool DecodesCrossLanguageGoldenFrame() noexcept {
    constexpr Frame golden{
        std::byte{0x45}, std::byte{0x32}, std::byte{0x50}, std::byte{0x49},
        std::byte{0x02}, std::byte{0x00}, std::byte{0x03}, std::byte{0x00},
        std::byte{0x20}, std::byte{0x00}, std::byte{0x00}, std::byte{0x00},
        std::byte{0x08}, std::byte{0x07}, std::byte{0x06}, std::byte{0x05},
        std::byte{0x04}, std::byte{0x03}, std::byte{0x02}, std::byte{0x01},
        std::byte{0x88}, std::byte{0x77}, std::byte{0x66}, std::byte{0x55},
        std::byte{0x44}, std::byte{0x33}, std::byte{0x22}, std::byte{0x11},
        std::byte{0x00}, std::byte{0x00}, std::byte{0x00}, std::byte{0x00}};
    constexpr std::uint64_t observed = 0x1122334455667788ULL;
    PhysicalInputV2Report result{};
    return DecodePhysicalInputV2Frame(golden, 0, 0, observed + 1, true, result) &&
           result.sequence == 0x0102030405060708ULL &&
           result.observed_qpc_ns == observed && result.raw_input_available &&
           result.manual_input_active;
}

constexpr bool TimeoutDoesNotExtendOnRetransmission() noexcept {
    PhysicalInputV2State state{};
    state.BeginConnection();
    const auto first = ValidFrame(1, 1);
    const auto repeat = ValidFrame(1, 2);
    if (!state.Update(first, kObservation, true)) return false;
    if (!state.Update(repeat, kObservation + kTimeout - 1, true)) return false;
    const auto before = state.Snapshot(kObservation + kTimeout - 1, true);
    const auto at = state.Snapshot(kObservation + kTimeout, true);
    return before.available && !before.manual_input_active &&
           !at.available && at.manual_input_active;
}

constexpr bool ReconnectStartsUnavailable() noexcept {
    PhysicalInputV2State state{};
    state.BeginConnection();
    if (!state.Update(ValidFrame(), kObservation, true)) return false;
    state.BeginConnection();
    const auto empty = state.Snapshot(kObservation, true);
    if (empty.available || !empty.manual_input_active) return false;
    return state.Update(ValidFrame(1, 1), kObservation, true);
}

constexpr bool InvalidInputStopsTheConnection() noexcept {
    PhysicalInputV2State state{};
    state.BeginConnection();
    if (!state.Update(ValidFrame(), kObservation, true)) return false;
    if (state.Update(ValidFrame(0, 2), kObservation, true)) return false;
    const auto after = state.Snapshot(kObservation, true);
    return !after.available && after.manual_input_active &&
           !state.Update(ValidFrame(1, 3), kObservation, true);
}

constexpr bool FlagStatesRemainFailSafe() noexcept {
    PhysicalInputV2State state{};
    state.BeginConnection();
    if (!state.Update(ValidFrame(3, 1), kObservation, true)) return false;
    const auto active = state.Snapshot(kObservation, true);
    if (!active.available || !active.manual_input_active) return false;
    if (!state.Update(ValidFrame(2, 2, kObservation + 1), kObservation + 1, true)) return false;
    const auto unavailable = state.Snapshot(kObservation + 1, true);
    return !unavailable.available && unavailable.manual_input_active;
}

constexpr bool RegressedOrUnverifiedClockCannotRevivePriorReport() noexcept {
    PhysicalInputV2State state{};
    state.BeginConnection();
    if (!state.Update(ValidFrame(), kObservation + 10, true)) return false;
    const auto bad = state.Snapshot(kObservation + 5, true);
    const auto later = state.Snapshot(kObservation + 15, true);
    if (bad.available || !bad.manual_input_active || later.available ||
        !later.manual_input_active) return false;
    state.BeginConnection();
    if (!state.Update(ValidFrame(), kObservation, true)) return false;
    const auto unverified = state.Snapshot(kObservation, false);
    const auto restored = state.Snapshot(kObservation, true);
    return !unverified.available && unverified.manual_input_active &&
           !restored.available && restored.manual_input_active;
}

constexpr bool RejectsMalformedFrames() noexcept {
    auto bad_magic = ValidFrame(); bad_magic[2] = std::byte{'X'};
    auto bad_version = ValidFrame(); PutLE(bad_version, 4, 1, 2);
    auto bad_size = ValidFrame(); PutLE(bad_size, 8, 31, 4);
    auto bad_reserved = ValidFrame(); PutLE(bad_reserved, 28, 1, 4);
    auto bad_flags = ValidFrame(); PutLE(bad_flags, 6, 4, 2);
    auto contradictory = ValidFrame(0);
    return RejectsAndClears(bad_magic) && RejectsAndClears(bad_version) &&
           RejectsAndClears(bad_size) && RejectsAndClears(bad_reserved) &&
           RejectsAndClears(bad_flags) && RejectsAndClears(contradictory);
}

constexpr bool RejectsWrongLength() noexcept {
    const auto frame = ValidFrame();
    PhysicalInputV2Report result{1, kObservation, true, false};
    const auto short_frame = std::span<const std::byte>{frame}.first(31);
    return !DecodePhysicalInputV2Frame(short_frame, 0, 0, kObservation, true, result) &&
           !result.raw_input_available && result.manual_input_active;
}

constexpr bool RejectsOversizedFrameAndUnverifiedClock() noexcept {
    std::array<std::byte, 33> oversized{};
    const auto valid = ValidFrame();
    for (std::size_t i = 0; i < valid.size(); ++i) oversized[i] = valid[i];
    PhysicalInputV2Report result{7, kObservation, true, false};
    if (DecodePhysicalInputV2Frame(oversized, 0, 0, kObservation, true, result)) {
        return false;
    }
    if (result.raw_input_available || !result.manual_input_active) return false;
    result = {7, kObservation, true, false};
    return !DecodePhysicalInputV2Frame(valid, 0, 0, kObservation, false, result) &&
           result.sequence == 0 && result.observed_qpc_ns == 0 &&
           !result.raw_input_available && result.manual_input_active;
}

constexpr bool RegressedUpdateClockCannotRevivePriorReport() noexcept {
    PhysicalInputV2State state{};
    state.BeginConnection();
    if (!state.Update(ValidFrame(), kObservation + 10, true)) return false;
    if (state.Update(ValidFrame(1, 2), kObservation + 9, true)) return false;
    const auto later = state.Snapshot(kObservation + 11, true);
    return !later.available && later.manual_input_active &&
           !state.Update(ValidFrame(1, 3), kObservation + 11, true);
}

constexpr bool ConnectionBoundaryRejectsPreAuthenticationObservation() noexcept {
    ConnectionBoundPhysicalInputV2State state{};
    if (!state.BeginConnection(kObservation + 10, true, true)) return false;
    if (state.Update(ValidFrame(1, 1, kObservation), kObservation + 11, true)) return false;
    const auto result = state.Snapshot(kObservation + 11, true);
    return !result.available && result.manual_input_active &&
           !state.Update(ValidFrame(1, 2, kObservation + 12), kObservation + 12, true);
}

constexpr bool ConnectionBoundaryRejectsEqualTimeAndUnverifiedIdentity() noexcept {
    ConnectionBoundPhysicalInputV2State state{};
    if (state.BeginConnection(kObservation, false, true)) return false;
    if (state.BeginConnection(kObservation, true, false)) return false;
    if (state.BeginConnection(0, true, true)) return false;
    if (!state.BeginConnection(kObservation, true, true)) return false;
    return !state.Update(ValidFrame(1, 1, kObservation), kObservation + 1, true);
}

constexpr bool ConnectionBoundaryAcceptsNewObservation() noexcept {
    ConnectionBoundPhysicalInputV2State state{};
    if (!state.BeginConnection(kObservation, true, true)) return false;
    const auto initial = state.Snapshot(kObservation, true);
    if (initial.available || !initial.manual_input_active) return false;
    if (!state.Update(ValidFrame(1, 1, kObservation + 1), kObservation + 1, true)) {
        return false;
    }
    const auto fresh = state.Snapshot(kObservation + 1, true);
    return fresh.available && !fresh.manual_input_active;
}

constexpr bool ReconnectCannotReuseEarlierGeneration() noexcept {
    ConnectionBoundPhysicalInputV2State state{};
    if (!state.BeginConnection(kObservation, true, true)) return false;
    if (!state.Update(ValidFrame(1, 1, kObservation + 1), kObservation + 1, true)) {
        return false;
    }
    if (!state.BeginConnection(kObservation + 2, true, true)) return false;
    const auto initial = state.Snapshot(kObservation + 2, true);
    if (initial.available || !initial.manual_input_active) return false;
    return !state.Update(ValidFrame(1, 1, kObservation + 1), kObservation + 3, true);
}

constexpr bool RejectsChangedFlagsForSameObservation(std::uint16_t first_flags,
                                                       std::uint16_t later_flags) noexcept {
    PhysicalInputV2State state{};
    state.BeginConnection();
    if (!state.Update(ValidFrame(first_flags, 1), kObservation, true)) return false;
    if (state.Update(ValidFrame(later_flags, 2), kObservation, true)) return false;
    const auto unavailable = state.Snapshot(kObservation, true);
    return !unavailable.available && unavailable.manual_input_active;
}

constexpr bool BoundClockHighWaterSurvivesDisconnect() noexcept {
    ConnectionBoundPhysicalInputV2State state{};
    if (!state.BeginConnection(kObservation, true, true)) return false;
    if (!state.Update(ValidFrame(1, 1, kObservation + 1), kObservation + 5, true)) {
        return false;
    }
    state.Disconnect();
    if (state.BeginConnection(kObservation + 4, true, true)) return false;
    if (!state.BeginConnection(kObservation + 5, true, true)) return false;
    if (state.Update(ValidFrame(1, 1, kObservation + 1), kObservation + 6, true)) {
        return false;
    }
    if (!state.BeginConnection(kObservation + 6, true, true)) return false;
    if (!state.Update(ValidFrame(1, 1, kObservation + 7), kObservation + 7, true)) {
        return false;
    }
    const auto fresh = state.Snapshot(kObservation + 7, true);
    return fresh.available && !fresh.manual_input_active;
}

constexpr bool BoundClockRollbackCannotResetHighWater() noexcept {
    ConnectionBoundPhysicalInputV2State state{};
    if (!state.BeginConnection(kObservation, true, true)) return false;
    if (!state.Update(ValidFrame(1, 1, kObservation + 1), kObservation + 10, true)) {
        return false;
    }
    const auto rollback = state.Snapshot(kObservation + 9, true);
    if (rollback.available || !rollback.manual_input_active) return false;
    state.Disconnect();
    return !state.BeginConnection(kObservation + 9, true, true);
}

constexpr bool BoundHighWaterIncludesRejectedAndDisconnectedReads() noexcept {
    ConnectionBoundPhysicalInputV2State state{};
    if (!state.BeginConnection(kObservation, true, true)) return false;
    if (!state.Update(ValidFrame(1, 1, kObservation + 1), kObservation + 10, true)) {
        return false;
    }
    auto malformed = ValidFrame(1, 2, kObservation + 20);
    malformed[0] = std::byte{'X'};
    if (state.Update(malformed, kObservation + 1000, true)) return false;
    if (state.BeginConnection(kObservation + 500, true, true)) return false;
    const auto disconnected = state.Snapshot(kObservation + 2000, true);
    if (disconnected.available || !disconnected.manual_input_active) return false;
    if (state.BeginConnection(kObservation + 1500, true, true)) return false;
    return state.BeginConnection(kObservation + 2000, true, true);
}

constexpr bool UnverifiedClockCannotRaiseHighWater() noexcept {
    ConnectionBoundPhysicalInputV2State state{};
    if (!state.BeginConnection(kObservation, true, true)) return false;
    if (!state.Update(ValidFrame(1, 1, kObservation + 1), kObservation + 10, true)) {
        return false;
    }
    state.Disconnect();
    const auto unavailable = state.Snapshot(std::numeric_limits<std::uint64_t>::max(), false);
    return !unavailable.available && unavailable.manual_input_active &&
           state.BeginConnection(kObservation + 10, true, true);
}

constexpr bool BoundEqualTimeFlagsMustMatch() noexcept {
    ConnectionBoundPhysicalInputV2State state{};
    if (!state.BeginConnection(kObservation, true, true)) return false;
    if (!state.Update(ValidFrame(3, 1, kObservation + 1), kObservation + 1, true)) {
        return false;
    }
    if (state.Update(ValidFrame(1, 2, kObservation + 1), kObservation + 2, true)) {
        return false;
    }
    const auto unavailable = state.Snapshot(kObservation + 2, true);
    return !unavailable.available && unavailable.manual_input_active;
}

constexpr bool BoundEqualTimeRetransmissionDoesNotExtendExpiry() noexcept {
    ConnectionBoundPhysicalInputV2State state{};
    if (!state.BeginConnection(kObservation, true, true)) return false;
    if (!state.Update(ValidFrame(3, 1, kObservation + 1), kObservation + 1, true)) {
        return false;
    }
    if (!state.Update(ValidFrame(3, 2, kObservation + 1),
                      kObservation + kTimeout, true)) return false;
    const auto fresh = state.Snapshot(kObservation + kTimeout, true);
    const auto expired = state.Snapshot(kObservation + kTimeout + 1, true);
    return fresh.available && fresh.manual_input_active &&
           !expired.available && expired.manual_input_active;
}

constexpr bool BoundDisconnectedUpdateRaisesVerifiedHighWater() noexcept {
    ConnectionBoundPhysicalInputV2State state{};
    if (state.Update(ValidFrame(), kObservation + 1000, true)) return false;
    if (state.BeginConnection(kObservation + 500, true, true)) return false;
    return state.BeginConnection(kObservation + 1000, true, true);
}

#if __has_include("ets2ap/plugin/physical_input_v2.h")
static_assert(std::wstring_view{ets2ap::plugin::kPhysicalInputV2PipeName} ==
              LR"(\\.\pipe\ETS2AP_PhysicalInput_v2)");
#endif
static_assert(!std::is_copy_constructible_v<ConnectionBoundPhysicalInputV2State>);
static_assert(!std::is_copy_assignable_v<ConnectionBoundPhysicalInputV2State>);
static_assert(!std::is_move_constructible_v<ConnectionBoundPhysicalInputV2State>);
static_assert(!std::is_move_assignable_v<ConnectionBoundPhysicalInputV2State>);
static_assert(Accepts(ValidFrame()));
static_assert(Accepts(ValidFrame(2)));
static_assert(Accepts(ValidFrame(3)));
static_assert(DecodesUnalignedLittleEndianFields());
static_assert(DecodesCrossLanguageGoldenFrame());
static_assert(RejectsMalformedFrames());
static_assert(RejectsWrongLength());
static_assert(RejectsOversizedFrameAndUnverifiedClock());
static_assert(!Accepts(ValidFrame(1, 0)));
static_assert(!Accepts(ValidFrame(1, 2), 2, kObservation));
static_assert(!Accepts(ValidFrame(1, 1), 2, kObservation));
static_assert(!Accepts(ValidFrame(1, 2), 1, 0));
static_assert(!Accepts(ValidFrame(1, 2), 0, kObservation));
static_assert(!Accepts(ValidFrame(1, 1), std::numeric_limits<std::uint64_t>::max(), kObservation));
static_assert(!Accepts(ValidFrame(1, 1, 0)));
static_assert(!Accepts(ValidFrame(1, 1, kObservation + 1)));
static_assert(!Accepts(ValidFrame(1, 2, kObservation - 1), 1, kObservation));
static_assert(Accepts(ValidFrame(1, 2, kObservation), 1, kObservation));
static_assert(Accepts(ValidFrame(), 0, 0, kObservation + kTimeout - 1));
static_assert(!Accepts(ValidFrame(), 0, 0, kObservation + kTimeout));
static_assert(!Accepts(ValidFrame(), 0, 0, kObservation, false));
static_assert(Accepts(ValidFrame(1, 1, std::numeric_limits<std::uint64_t>::max()),
                      0, 0, std::numeric_limits<std::uint64_t>::max()));
static_assert(!Accepts(ValidFrame(1, 1, std::numeric_limits<std::uint64_t>::max()),
                       0, 0, 0));
static_assert(TimeoutDoesNotExtendOnRetransmission());
static_assert(ReconnectStartsUnavailable());
static_assert(InvalidInputStopsTheConnection());
static_assert(FlagStatesRemainFailSafe());
static_assert(RegressedOrUnverifiedClockCannotRevivePriorReport());
static_assert(RegressedUpdateClockCannotRevivePriorReport());
static_assert(ConnectionBoundaryRejectsPreAuthenticationObservation());
static_assert(ConnectionBoundaryRejectsEqualTimeAndUnverifiedIdentity());
static_assert(ConnectionBoundaryAcceptsNewObservation());
static_assert(ReconnectCannotReuseEarlierGeneration());
static_assert(RejectsChangedFlagsForSameObservation(3, 1));
static_assert(RejectsChangedFlagsForSameObservation(1, 3));
static_assert(RejectsChangedFlagsForSameObservation(1, 2));
static_assert(RejectsChangedFlagsForSameObservation(2, 1));
static_assert(BoundClockHighWaterSurvivesDisconnect());
static_assert(BoundClockRollbackCannotResetHighWater());
static_assert(BoundHighWaterIncludesRejectedAndDisconnectedReads());
static_assert(UnverifiedClockCannotRaiseHighWater());
static_assert(BoundEqualTimeFlagsMustMatch());
static_assert(BoundEqualTimeRetransmissionDoesNotExtendExpiry());
static_assert(BoundDisconnectedUpdateRaisesVerifiedHighWater());

} // namespace
