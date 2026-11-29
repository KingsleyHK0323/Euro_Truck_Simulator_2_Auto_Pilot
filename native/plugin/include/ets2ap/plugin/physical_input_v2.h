// Edited by: OpenAI-Codex_native_safety
#pragma once

#include <cstddef>
#include <cstdint>
#include <span>

namespace ets2ap::plugin {

inline constexpr wchar_t kPhysicalInputV2PipeName[] =
    LR"(\\.\pipe\ETS2AP_PhysicalInput_v2)";
inline constexpr std::size_t kPhysicalInputV2FrameSize = 32;
inline constexpr std::uint64_t kPhysicalInputV2TimeoutNs = 250'000'000ULL;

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

namespace physical_input_v2_detail {

[[nodiscard]] constexpr std::uint64_t ReadLittleEndian(
    const std::byte* bytes, std::size_t count) noexcept {
    std::uint64_t value = 0;
    for (std::size_t index = 0; index < count; ++index) {
        value |= static_cast<std::uint64_t>(std::to_integer<std::uint8_t>(bytes[index]))
                 << (8 * index);
    }
    return value;
}

[[nodiscard]] constexpr bool Fresh(std::uint64_t observed_qpc_ns,
                                   std::uint64_t now_qpc_ns) noexcept {
    return observed_qpc_ns != 0 && observed_qpc_ns <= now_qpc_ns &&
           now_qpc_ns - observed_qpc_ns < kPhysicalInputV2TimeoutNs;
}

} // namespace physical_input_v2_detail

// The caller must independently verify the peer and shared QPC time domain.
// Rejection always clears the output to the unavailable/manual-active state.
[[nodiscard]] constexpr bool DecodePhysicalInputV2Frame(
    std::span<const std::byte> frame, std::uint64_t previous_sequence,
    std::uint64_t previous_observed_qpc_ns, std::uint64_t now_qpc_ns,
    bool shared_qpc_timebase_verified, PhysicalInputV2Report& out) noexcept {
    out = {};
    if (!shared_qpc_timebase_verified || frame.size() != kPhysicalInputV2FrameSize ||
        frame[0] != std::byte{'E'} || frame[1] != std::byte{'2'} ||
        frame[2] != std::byte{'P'} || frame[3] != std::byte{'I'} ||
        physical_input_v2_detail::ReadLittleEndian(frame.data() + 4, 2) != 2 ||
        physical_input_v2_detail::ReadLittleEndian(frame.data() + 8, 4) !=
            kPhysicalInputV2FrameSize ||
        physical_input_v2_detail::ReadLittleEndian(frame.data() + 28, 4) != 0) {
        return false;
    }

    const auto flags = physical_input_v2_detail::ReadLittleEndian(frame.data() + 6, 2);
    if ((flags & ~std::uint64_t{3}) != 0) return false;
    const bool available = (flags & 1U) != 0;
    const bool manual_active = (flags & 2U) != 0;
    if (!available && !manual_active) return false;

    const auto sequence = physical_input_v2_detail::ReadLittleEndian(frame.data() + 12, 8);
    const auto observed = physical_input_v2_detail::ReadLittleEndian(frame.data() + 20, 8);
    if ((previous_sequence == 0) != (previous_observed_qpc_ns == 0)) return false;
    if (sequence == 0 || sequence <= previous_sequence ||
        observed < previous_observed_qpc_ns ||
        !physical_input_v2_detail::Fresh(observed, now_qpc_ns)) {
        return false;
    }
    out = {sequence, observed, available, manual_active};
    return true;
}

// This low-level model does not enforce observation after peer authentication.
// Do not wire it to a v2 pipe without the connection-bound gate below or an
// equivalent independently reviewed boundary.
// This isolated model is not synchronized; callers must serialize all access.
// An invalid frame or unverified/regressed clock disconnects the model.
class PhysicalInputV2State {
public:
    constexpr void BeginConnection() noexcept {
        Disconnect();
        connected_ = true;
    }

    constexpr void Disconnect() noexcept {
        report_ = {};
        previous_sequence_ = 0;
        previous_observed_qpc_ns_ = 0;
        previous_now_qpc_ns_ = 0;
        connected_ = false;
        has_report_ = false;
    }

    [[nodiscard]] constexpr bool Update(std::span<const std::byte> frame,
                                        std::uint64_t now_qpc_ns,
                                        bool shared_qpc_timebase_verified) noexcept {
        if (!connected_ || !shared_qpc_timebase_verified || now_qpc_ns == 0 ||
            (previous_now_qpc_ns_ != 0 && now_qpc_ns < previous_now_qpc_ns_)) {
            Disconnect();
            return false;
        }
        PhysicalInputV2Report next{};
        if (!DecodePhysicalInputV2Frame(frame, previous_sequence_,
                                        previous_observed_qpc_ns_, now_qpc_ns,
                                        shared_qpc_timebase_verified, next)) {
            Disconnect();
            return false;
        }
        if (has_report_ && next.observed_qpc_ns == previous_observed_qpc_ns_ &&
            (next.raw_input_available != report_.raw_input_available ||
             next.manual_input_active != report_.manual_input_active)) {
            Disconnect();
            return false;
        }
        previous_sequence_ = next.sequence;
        previous_observed_qpc_ns_ = next.observed_qpc_ns;
        previous_now_qpc_ns_ = now_qpc_ns;
        report_ = next;
        has_report_ = true;
        return true;
    }

    [[nodiscard]] constexpr PhysicalInputV2Observation Snapshot(
        std::uint64_t now_qpc_ns, bool shared_qpc_timebase_verified) noexcept {
        if (!connected_) return {};
        if (!shared_qpc_timebase_verified || now_qpc_ns == 0 ||
            (previous_now_qpc_ns_ != 0 && now_qpc_ns < previous_now_qpc_ns_)) {
            Disconnect();
            return {};
        }
        previous_now_qpc_ns_ = now_qpc_ns;
        if (!has_report_) return {};
        if (!physical_input_v2_detail::Fresh(report_.observed_qpc_ns, now_qpc_ns)) {
            report_ = {};
            has_report_ = false;
            return {};
        }
        if (!report_.raw_input_available) return {};
        return {true, report_.manual_input_active};
    }

private:
    PhysicalInputV2Report report_{};
    std::uint64_t previous_sequence_{};
    std::uint64_t previous_observed_qpc_ns_{};
    std::uint64_t previous_now_qpc_ns_{};
    bool connected_{};
    bool has_report_{};
};

// Call only after the peers have independently authenticated and a shared QPC
// domain has been established. The booleans are caller assertions, not proofs.
// All access must be serialized by the future integration.
class ConnectionBoundPhysicalInputV2State {
public:
    constexpr ConnectionBoundPhysicalInputV2State() noexcept = default;
    ConnectionBoundPhysicalInputV2State(const ConnectionBoundPhysicalInputV2State&) = delete;
    ConnectionBoundPhysicalInputV2State& operator=(const ConnectionBoundPhysicalInputV2State&) = delete;
    ConnectionBoundPhysicalInputV2State(ConnectionBoundPhysicalInputV2State&&) = delete;
    ConnectionBoundPhysicalInputV2State& operator=(ConnectionBoundPhysicalInputV2State&&) = delete;

    [[nodiscard]] constexpr bool BeginConnection(
        std::uint64_t authenticated_at_qpc_ns, bool peer_identity_verified,
        bool shared_qpc_timebase_verified) noexcept {
        Disconnect();
        if (!ObserveVerifiedNow(authenticated_at_qpc_ns, shared_qpc_timebase_verified)) {
            return false;
        }
        if (authenticated_at_qpc_ns == 0 || !peer_identity_verified ||
            !shared_qpc_timebase_verified) {
            return false;
        }
        if (authenticated_at_qpc_ns < last_verified_now_qpc_ns_ ||
            authenticated_at_qpc_ns < last_accepted_observed_qpc_ns_) {
            return false;
        }
        last_verified_now_qpc_ns_ = authenticated_at_qpc_ns;
        authenticated_at_qpc_ns_ = authenticated_at_qpc_ns;
        state_.BeginConnection();
        return true;
    }

    constexpr void Disconnect() noexcept {
        state_.Disconnect();
        authenticated_at_qpc_ns_ = 0;
    }

    [[nodiscard]] constexpr bool Update(
        std::span<const std::byte> frame, std::uint64_t now_qpc_ns,
        bool shared_qpc_timebase_verified) noexcept {
        if (!ObserveVerifiedNow(now_qpc_ns, shared_qpc_timebase_verified)) {
            Disconnect();
            return false;
        }
        if (authenticated_at_qpc_ns_ == 0 || !shared_qpc_timebase_verified ||
            now_qpc_ns < authenticated_at_qpc_ns_) {
            Disconnect();
            return false;
        }
        if (now_qpc_ns < last_verified_now_qpc_ns_) {
            Disconnect();
            return false;
        }
        last_verified_now_qpc_ns_ = now_qpc_ns;
        PhysicalInputV2Report report{};
        if (!DecodePhysicalInputV2Frame(frame, 0, 0, now_qpc_ns,
                                        shared_qpc_timebase_verified, report) ||
            report.observed_qpc_ns <= authenticated_at_qpc_ns_ ||
            !state_.Update(frame, now_qpc_ns, shared_qpc_timebase_verified)) {
            Disconnect();
            return false;
        }
        if (report.observed_qpc_ns < last_accepted_observed_qpc_ns_) {
            Disconnect();
            return false;
        }
        last_accepted_observed_qpc_ns_ = report.observed_qpc_ns;
        return true;
    }

    [[nodiscard]] constexpr PhysicalInputV2Observation Snapshot(
        std::uint64_t now_qpc_ns, bool shared_qpc_timebase_verified) noexcept {
        if (!ObserveVerifiedNow(now_qpc_ns, shared_qpc_timebase_verified)) {
            Disconnect();
            return {};
        }
        if (authenticated_at_qpc_ns_ == 0 || !shared_qpc_timebase_verified ||
            now_qpc_ns < authenticated_at_qpc_ns_) {
            Disconnect();
            return {};
        }
        if (now_qpc_ns < last_verified_now_qpc_ns_) {
            Disconnect();
            return {};
        }
        last_verified_now_qpc_ns_ = now_qpc_ns;
        return state_.Snapshot(now_qpc_ns, shared_qpc_timebase_verified);
    }

private:
    [[nodiscard]] constexpr bool ObserveVerifiedNow(
        std::uint64_t now_qpc_ns, bool shared_qpc_timebase_verified) noexcept {
        if (!shared_qpc_timebase_verified || now_qpc_ns == 0 ||
            now_qpc_ns < last_verified_now_qpc_ns_) {
            return false;
        }
        last_verified_now_qpc_ns_ = now_qpc_ns;
        return true;
    }

    PhysicalInputV2State state_{};
    std::uint64_t authenticated_at_qpc_ns_{};
    // High-water marks survive Disconnect and only cover supplied verified times.
    std::uint64_t last_verified_now_qpc_ns_{};
    std::uint64_t last_accepted_observed_qpc_ns_{};
};

} // namespace ets2ap::plugin
