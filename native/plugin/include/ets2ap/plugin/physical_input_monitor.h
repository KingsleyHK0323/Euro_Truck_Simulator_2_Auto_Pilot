// Edited by: OpenAI-Codex (OpenAI-Codex_Responsible: Source_Code)
#pragma once

#include <chrono>
#include <cstddef>
#include <cstdint>
#include <mutex>
#include <optional>
#include <span>

namespace ets2ap::plugin {

inline constexpr std::size_t kKeyboardInputFrameSize = 24;
inline constexpr std::size_t kTimestampedInputFrameSize = 32;
inline constexpr auto kKeyboardInputReportTimeout = std::chrono::milliseconds{250};

struct KeyboardInputReport {
    std::uint64_t sequence{};
    bool raw_input_available{};
    bool manual_input_active{true};
    bool ui_authorized{}; // Edited by: OpenAI-Codex_native_readiness
    std::uint64_t observed_qpc_ns{};
};

struct KeyboardInputObservation {
    bool available{};
    bool manual_input_active{true};
    bool ui_authorized{};
};

bool DecodeKeyboardInputFrame(std::span<const std::byte> frame,
                              std::uint64_t previous_sequence,
                              KeyboardInputReport& report) noexcept;

class KeyboardInputReportState {
public:
    void BeginConnection(std::uint64_t authenticated_qpc_ns = 0) noexcept;
    bool Update(const KeyboardInputReport& report,
                std::chrono::steady_clock::time_point received_at,
                std::uint64_t received_qpc_ns = 0) noexcept;
    void Disconnect() noexcept;
    KeyboardInputObservation Snapshot(
        std::chrono::steady_clock::time_point now) const noexcept;

private:
    mutable std::mutex mutex_{};
    KeyboardInputReport report_{};
    std::chrono::steady_clock::time_point received_at_{};
    bool connected_{};
    bool has_report_{};
    std::uint64_t authenticated_qpc_ns_{};
    std::uint64_t last_received_qpc_ns_{};
    std::chrono::steady_clock::time_point observed_at_{};
};

KeyboardInputReportState& GlobalKeyboardInputReportState() noexcept;

struct PhysicalInputTopology {
    std::uint32_t connected_xinput_slots{};
    std::uint32_t keyboards{};
    std::uint32_t mice{};
    std::uint32_t hid_devices{};
    bool operator==(const PhysicalInputTopology&) const = default;
};

struct PhysicalInputSample {
    bool keyboard_state_observed{};
    bool xinput_probe_available{};
    bool device_inventory_available{};
    bool keyboard_active{};
    bool xinput_active{};
    bool unclassified_hid_present{};
    bool coverage_validated{}; // Production remains false until device coverage is verified in game.
    PhysicalInputTopology topology{};
};

using KeyboardStateReader = std::uint16_t (*)(int key) noexcept;

// GetAsyncKeyState cannot distinguish an all-zero key scan from access failure.
// Only a high-order key-down bit is positive evidence of an observable state.
bool HasObservableKeyboardActivity(KeyboardStateReader read_key_state) noexcept;

struct PhysicalInputStatus {
    bool sample_valid{};
    bool healthy{};
    bool manual_input_active{true};
    std::optional<PhysicalInputTopology> topology{};
};

PhysicalInputStatus EvaluatePhysicalInputSample(const PhysicalInputSample& sample) noexcept;
PhysicalInputSample ReadSystemPhysicalInputSample(
    KeyboardInputObservation keyboard_input = {}) noexcept;

} // namespace ets2ap::plugin
