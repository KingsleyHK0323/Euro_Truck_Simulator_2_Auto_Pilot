// Edited by: OpenAI-Codex (OpenAI-Codex_Responsible: Source_Code)
// Edited by: OpenAI-Codex_Source_Code
#pragma once

#include "ets2ap/input/control_core.h"
#include "ets2ap/input/steering_curve.h"
#include "ets2ap/plugin/physical_input_monitor.h"
#include "ets2ap/plugin/telemetry_plugin.h"

#include <array>
#include <atomic>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <functional>
#include <mutex>
#include <optional>
#include <span>
#include <stop_token>
#include <thread>
#include <vector>

namespace ets2ap::plugin {

struct TruckSteeringCalibration {
    TruckConfiguration measured_model;
    std::vector<input::SteeringCurvePoint> curve;
    // A repeated truck notification creates a different instance, even for the same SDK IDs.
    std::shared_ptr<const TruckConfiguration> configuration;
};

struct ControlHostOptions {
    std::function<std::optional<std::uint64_t>()> now_ns{};
    std::function<bool(const input::ControlSnapshot&, std::uint64_t, std::uint64_t)> apply_output{};
    std::function<std::uint64_t()> device_activity{};
    std::function<void()> force_neutral{};
    std::function<PhysicalInputStatus()> sample_physical_input{};
    std::chrono::milliseconds tick_interval{10};
    std::function<bool()> ui_authorized{}; // Edited by: OpenAI-Codex_native_readiness
    std::function<void()> invalidate_input_connection{};
    std::function<TelemetryControlSnapshot(std::uint64_t)> telemetry{};
    std::function<std::shared_ptr<const TruckSteeringCalibration>()> steering_calibration{};
};

class ControlHost {
public:
    explicit ControlHost(ControlHostOptions options);
    ~ControlHost();
    ControlHost(const ControlHost&) = delete;
    ControlHost& operator=(const ControlHost&) = delete;

    bool Start() noexcept;
    void Stop() noexcept;
    bool IsRunning() const noexcept;
    PhysicalInputStatus GetPhysicalInputStatus() noexcept;
    bool Connect() noexcept;
    input::CommandResult AcceptCommand(std::span<const std::byte> packet,
                                       const input::SafetyGates& gates = {}) noexcept;
    input::ControlSnapshot Snapshot() noexcept;
    std::optional<std::array<std::byte, 68>> EncodeStatus() noexcept;
    void SetManualInput(bool active) noexcept;
    void Disconnect() noexcept;
    void TruckConfigurationChanged() noexcept;

private:
    void Run(std::stop_token stop_token) noexcept;
    void TickAndPublish() noexcept;
    void RefreshPhysicalInputLocked() noexcept;
    std::optional<std::uint64_t> ReadNowNsLocked() noexcept;
    std::optional<double> SteeringLimitLocked(std::uint64_t now_ns) const noexcept;
    bool PublishLocked(std::uint64_t now_ns) noexcept;
    void ForceNeutralLocked() noexcept;

    ControlHostOptions options_{};
    mutable std::mutex lifecycle_mutex_{};
    std::mutex operation_mutex_{};
    input::ControlCore core_{};
    PhysicalInputStatus physical_input_status_{};
    bool sampled_input_topology_{};
    std::uint64_t device_activity_{};
    std::jthread worker_{};
    std::atomic<bool> running_{false};
    std::uint64_t last_clock_ns_{};
};

ControlHost& GlobalControlHost() noexcept;

} // namespace ets2ap::plugin
