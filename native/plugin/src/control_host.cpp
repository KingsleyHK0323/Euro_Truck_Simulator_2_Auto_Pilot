// Edited by: OpenAI-Codex (OpenAI-Codex_Responsible: Source_Code)
// Edited by: OpenAI-Codex_Source_Code
#include "ets2ap/plugin/control_host.h"

#include "ets2ap/plugin/input_plugin.h"
#include "ets2ap/plugin/telemetry_plugin.h"

#include <algorithm>
#include <cmath>
#include <utility>

namespace ets2ap::plugin {
namespace {

constexpr auto kMinimumTickInterval = std::chrono::milliseconds{1};
constexpr auto kMaximumTickInterval = std::chrono::milliseconds{10};

ControlHostOptions GlobalOptions() {
    ControlHostOptions options{};
    options.now_ns = [] { return GlobalInputPlugin().NowNs(); };
    options.telemetry = [](std::uint64_t now_ns) {
        return GlobalTelemetryPlugin().ControlSnapshot(now_ns);
    };
    // Production calibration is intentionally empty until ETS2 measurements are validated.
    options.device_activity = [] { return GlobalInputPlugin().DeviceActivity(); };
    options.apply_output = [](const input::ControlSnapshot& snapshot, std::uint64_t timestamp_ns,
                              std::uint64_t activity) {
        const bool engaged = snapshot.state == input::ControlState::Engaged;
        const InputCommand command{
            engaged ? static_cast<float>(snapshot.steering) : 0.0f,
            engaged ? static_cast<float>(snapshot.throttle) : 0.0f,
            engaged ? static_cast<float>(snapshot.brake) : 0.0f,
            engaged,
            timestamp_ns};
        return GlobalInputPlugin().SetCommand(command, activity);
    };
    options.force_neutral = [] { GlobalInputPlugin().Neutralize(); };
    options.invalidate_input_connection = [] { GlobalKeyboardInputReportState().Disconnect(); };
    options.ui_authorized = [] {
        return GlobalKeyboardInputReportState()
            .Snapshot(std::chrono::steady_clock::now()).ui_authorized;
    };
    options.sample_physical_input = [] {
        const auto keyboard_input = GlobalKeyboardInputReportState().Snapshot(
            std::chrono::steady_clock::now());
        return EvaluatePhysicalInputSample(ReadSystemPhysicalInputSample(keyboard_input));
    };
    return options;
}

} // namespace

ControlHost::ControlHost(ControlHostOptions options) : options_(std::move(options)) {}

ControlHost::~ControlHost() {
    Stop();
}

bool ControlHost::Start() noexcept {
    try {
        const std::lock_guard lifecycle_lock(lifecycle_mutex_);
        if (running_.load(std::memory_order_acquire)) return true;

        const std::lock_guard operation_lock(operation_mutex_);
        if (!options_.now_ns || !options_.device_activity || !options_.apply_output || !options_.force_neutral ||
            options_.tick_interval < kMinimumTickInterval ||
            options_.tick_interval > kMaximumTickInterval) {
            ForceNeutralLocked();
            return false;
        }

        const auto now_ns = ReadNowNsLocked();
        if (!now_ns || *now_ns == 0) {
            ForceNeutralLocked();
            return false;
        }

        core_.Disconnect();
        physical_input_status_ = {};
        sampled_input_topology_ = false;
        if (options_.invalidate_input_connection) options_.invalidate_input_connection();
        RefreshPhysicalInputLocked();
        if (!PublishLocked(*now_ns)) return false;

        worker_ = std::jthread([this](std::stop_token stop_token) { Run(stop_token); });
        running_.store(true, std::memory_order_release);
        return true;
    } catch (...) {
        try {
            const std::lock_guard operation_lock(operation_mutex_);
            core_.Disconnect();
            ForceNeutralLocked();
        } catch (...) {
        }
        return false;
    }
}

void ControlHost::Stop() noexcept {
    try {
        const std::lock_guard lifecycle_lock(lifecycle_mutex_);
        if (worker_.joinable()) {
            worker_.request_stop();
            running_.store(false, std::memory_order_release);
            worker_.join();
        }
        running_.store(false, std::memory_order_release);

        const std::lock_guard operation_lock(operation_mutex_);
        core_.Disconnect();
        const auto now_ns = ReadNowNsLocked();
        if (now_ns && *now_ns != 0) {
            (void)PublishLocked(*now_ns);
        }
        ForceNeutralLocked();
    } catch (...) {
        running_.store(false, std::memory_order_release);
        try {
            if (options_.force_neutral) options_.force_neutral();
        } catch (...) {
        }
    }
}

bool ControlHost::IsRunning() const noexcept {
    return running_.load(std::memory_order_acquire);
}

PhysicalInputStatus ControlHost::GetPhysicalInputStatus() noexcept {
    try {
        const std::lock_guard lock(operation_mutex_);
        return physical_input_status_;
    } catch (...) {
        return {false, false, true};
    }
}

bool ControlHost::Connect() noexcept {
    if (!IsRunning()) return false;
    try {
        const std::lock_guard lock(operation_mutex_);
        if (!IsRunning()) return false;
        const auto now_ns = ReadNowNsLocked();
        if (!now_ns || *now_ns == 0) {
            core_.Disconnect();
            ForceNeutralLocked();
            return false;
        }
        core_.Connect(*now_ns);
        return PublishLocked(*now_ns);
    } catch (...) {
        ForceNeutralLocked();
        return false;
    }
}

input::CommandResult ControlHost::AcceptCommand(std::span<const std::byte> packet,
                                                const input::SafetyGates& gates) noexcept {
    if (!IsRunning()) return {input::CommandOutcome::ConnectionFatal, true};
    try {
        const std::lock_guard lock(operation_mutex_);
        if (!IsRunning()) return {input::CommandOutcome::ConnectionFatal, true};
        const auto now_ns = ReadNowNsLocked();
        if (!now_ns || *now_ns == 0) {
            core_.Disconnect();
            ForceNeutralLocked();
            return {input::CommandOutcome::ConnectionFatal, true};
        }

        RefreshPhysicalInputLocked();
        input::SafetyGates effective_gates = gates;
        const auto limit = SteeringLimitLocked(*now_ns);
        if (!limit) effective_gates.telemetry_fresh = false;
        else if (std::isfinite(effective_gates.maximum_steering_ratio) &&
                 effective_gates.maximum_steering_ratio <= 1.0) {
            effective_gates.maximum_steering_ratio = std::min(*limit, effective_gates.maximum_steering_ratio);
        }
        effective_gates.explicit_ui_authorized = gates.explicit_ui_authorized &&
            options_.ui_authorized && options_.ui_authorized();
        effective_gates.input_monitor_healthy = gates.input_monitor_healthy &&
            physical_input_status_.healthy;
        effective_gates.manual_input_active = gates.manual_input_active ||
            physical_input_status_.manual_input_active;
        auto result = core_.AcceptCommand(packet, *now_ns, effective_gates);
        if (!PublishLocked(*now_ns)) {
            return {input::CommandOutcome::ConnectionFatal, true};
        }
        return result;
    } catch (...) {
        ForceNeutralLocked();
        return {input::CommandOutcome::ConnectionFatal, true};
    }
}

input::ControlSnapshot ControlHost::Snapshot() noexcept {
    try {
        const std::lock_guard lock(operation_mutex_);
        return core_.Snapshot();
    } catch (...) {
        return {};
    }
}

std::optional<std::array<std::byte, 68>> ControlHost::EncodeStatus() noexcept {
    try {
        const std::lock_guard lock(operation_mutex_);
        const auto now_ns = ReadNowNsLocked();
        if (!now_ns || *now_ns == 0) {
            core_.Disconnect();
            ForceNeutralLocked();
            return std::nullopt;
        }
        core_.Tick(*now_ns);
        return core_.EncodeStatus(*now_ns);
    } catch (...) {
        ForceNeutralLocked();
        return std::nullopt;
    }
}

void ControlHost::RefreshPhysicalInputLocked() noexcept {
    PhysicalInputStatus next{false, false, true};
    try {
        if (options_.sample_physical_input) next = options_.sample_physical_input();
    } catch (...) {
        next = {false, false, true};
    }
    if (!next.sample_valid) {
        next.healthy = false;
        next.manual_input_active = true;
    }

    const bool topology_changed = sampled_input_topology_ && next.topology != physical_input_status_.topology;
    std::uint64_t activity{};
    try { activity = options_.device_activity(); }
    catch (...) { activity = 0; }
    const bool activity_changed = sampled_input_topology_ && activity != device_activity_;
    device_activity_ = activity;
    if ((activity & 1ULL) == 0) {
        next.healthy = false;
        next.manual_input_active = true;
    }
    const bool lost_health = physical_input_status_.healthy && !next.healthy;
    sampled_input_topology_ = true;
    if (topology_changed || activity_changed) {
        next.healthy = false;
        next.manual_input_active = true;
        // Disconnect invalidates the old authenticated grant and forces a new pipe handshake.
        if (options_.invalidate_input_connection) {
            try { options_.invalidate_input_connection(); }
            catch (...) { core_.Disconnect(); }
        }
    }
    physical_input_status_ = next;
    // Losing a previously healthy monitor while engaged must neutralize output immediately.
    core_.SetManualInput(next.manual_input_active || lost_health);
}

void ControlHost::SetManualInput(bool active) noexcept {
    try {
        const std::lock_guard lock(operation_mutex_);
        core_.SetManualInput(active);
        if (!IsRunning()) {
            ForceNeutralLocked();
            return;
        }

        const auto now_ns = ReadNowNsLocked();
        if (!now_ns || *now_ns == 0 || !PublishLocked(*now_ns)) {
            core_.Disconnect();
            ForceNeutralLocked();
        }
    } catch (...) {
        ForceNeutralLocked();
    }
}

void ControlHost::Disconnect() noexcept {
    try {
        const std::lock_guard lock(operation_mutex_);
        core_.Disconnect();
        const auto now_ns = ReadNowNsLocked();
        if (!now_ns || *now_ns == 0 || !PublishLocked(*now_ns)) {
            ForceNeutralLocked();
        }
    } catch (...) {
        ForceNeutralLocked();
    }
}

void ControlHost::TruckConfigurationChanged() noexcept {
    const std::lock_guard lock(operation_mutex_);
    core_.Disconnect();
    ForceNeutralLocked(); // Also invalidates remaining SDK axes from an already captured input frame.
    if (options_.invalidate_input_connection) {
        try { options_.invalidate_input_connection(); } catch (...) {}
    }
}

void ControlHost::Run(std::stop_token stop_token) noexcept {
    try {
        auto next_tick = std::chrono::steady_clock::now() + options_.tick_interval;
        while (!stop_token.stop_requested()) {
            std::this_thread::sleep_until(next_tick);
            if (stop_token.stop_requested()) break;
            TickAndPublish();

            const auto now = std::chrono::steady_clock::now();
            next_tick += options_.tick_interval;
            if (next_tick <= now) next_tick = now + options_.tick_interval;
        }
    } catch (...) {
        running_.store(false, std::memory_order_release);
        try {
            const std::lock_guard lock(operation_mutex_);
            core_.Disconnect();
            ForceNeutralLocked();
        } catch (...) {
        }
    }
}

void ControlHost::TickAndPublish() noexcept {
    try {
        const std::lock_guard lock(operation_mutex_);
        const auto now_ns = ReadNowNsLocked();
        if (!now_ns || *now_ns == 0) {
            core_.Disconnect();
            ForceNeutralLocked();
            return;
        }
        RefreshPhysicalInputLocked();
        // Edited by: OpenAI-Codex_native_readiness
        if (!options_.ui_authorized || !options_.ui_authorized()) {
            core_.RevokeAuthorization();
        }
        core_.Tick(*now_ns);
        if (!PublishLocked(*now_ns)) core_.Disconnect();
    } catch (...) {
        ForceNeutralLocked();
    }
}

std::optional<std::uint64_t> ControlHost::ReadNowNsLocked() noexcept {
    try {
        const auto now = options_.now_ns ? options_.now_ns() : std::nullopt;
        if (!now || *now < last_clock_ns_) return std::nullopt;
        last_clock_ns_ = *now;
        return now;
    } catch (...) {
        return std::nullopt;
    }
}

std::optional<double> ControlHost::SteeringLimitLocked(std::uint64_t now_ns) const noexcept {
    if (!options_.steering_calibration || !options_.telemetry) return {};
    try {
        const auto calibration = options_.steering_calibration();
        const auto sample = options_.telemetry(now_ns);
        if (!calibration || !sample.fresh || !sample.speed_mps || !sample.truck ||
            sample.truck != calibration->configuration ||
            sample.truck->brand_id.empty() || sample.truck->model_id.empty() ||
            sample.truck->brand_id != calibration->measured_model.brand_id ||
            sample.truck->model_id != calibration->measured_model.model_id) return {};
        const auto limit = input::SteeringLimitForSpeed(calibration->curve, *sample.speed_mps);
        if (limit) return std::min(0.30, *limit);
    } catch (...) {}
    return {};
}

bool ControlHost::PublishLocked(std::uint64_t now_ns) noexcept {
    auto snapshot = core_.Snapshot();
    if (snapshot.state == input::ControlState::Engaged) {
        const auto limit = SteeringLimitLocked(now_ns);
        if (limit) core_.ConstrainSteering(*limit);
        else core_.RevokeAuthorization();
        snapshot = core_.Snapshot();
    }
    if (snapshot.state != input::ControlState::Engaged) {
        snapshot.steering = 0.0;
        snapshot.throttle = 0.0;
        snapshot.brake = 0.0;
    }

    try {
        if (options_.apply_output && options_.apply_output(snapshot, now_ns, device_activity_)) return true;
    } catch (...) {
    }

    core_.Disconnect();
    ForceNeutralLocked();
    return false;
}

void ControlHost::ForceNeutralLocked() noexcept {
    try {
        if (options_.force_neutral) options_.force_neutral();
    } catch (...) {
    }
}

ControlHost& GlobalControlHost() noexcept {
    static ControlHost host{GlobalOptions()};
    return host;
}

} // namespace ets2ap::plugin
