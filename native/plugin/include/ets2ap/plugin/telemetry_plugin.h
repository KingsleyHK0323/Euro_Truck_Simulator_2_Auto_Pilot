// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_native_axes
// Edited by: OpenAI-Codex_Source_Code
// Edited by: OpenAI-Codex_capture_resolution
#pragma once

#include "ets2ap/telemetry/shared_mapping.h"
#include "ets2ap/telemetry/state.h"

#include <scssdk_telemetry.h>

#include <array>
#include <mutex>
#include <cstdint>
#include <functional>
#include <memory>
#include <optional>
#include <string>

namespace ets2ap::plugin {

struct PluginOptions {
    telemetry::MappingNames mapping_names{};
    std::function<std::optional<std::uint64_t>()> now_ns{};
    std::function<void()> invalidate_truck_commands{};
};

struct TruckConfiguration {
    std::string brand_id;
    std::string model_id;
};

struct TelemetryControlSnapshot {
    bool fresh{};
    bool paused{};
    bool speed_limit_available{};
    std::optional<double> speed_mps{}; // Edited by: OpenAI-Codex_native_readiness
    std::shared_ptr<const TruckConfiguration> truck{};
};

class TelemetryPlugin {
public:
    scs_result_t Init(const scs_telemetry_init_params_v100_t* params, PluginOptions options = {});
    void Shutdown();
    TelemetryControlSnapshot ControlSnapshot(std::uint64_t now_ns) const noexcept;

private:
    struct ChannelContext {
        TelemetryPlugin* plugin{};
        std::size_t index{};
    };
    static SCSAPI_VOID OnEvent(scs_event_t event, const void* info, scs_context_t context);
    static SCSAPI_VOID OnChannel(scs_string_t name, scs_u32_t index,
                                 const scs_value_t* value, scs_context_t context);
    void HandleEvent(scs_event_t event, const void* info);
    void InvalidateTruck();
    void HandleChannel(std::size_t index, const scs_value_t* value) noexcept;
    std::uint64_t ReadChannelClock() const noexcept;
    bool AcceptObservationClock(std::uint64_t timestamp_ns) noexcept;
    void Publish(bool frame_end = false);
    void Log(scs_log_type_t type, const char* message) const;

    telemetry::TelemetryState state_{};
    std::unique_ptr<telemetry::TelemetryMapping> mapping_{};
    PluginOptions options_{};
    scs_log_t log_{};
    std::array<ChannelContext, 17> channel_contexts_{};
    mutable std::mutex control_mutex_;
    TelemetryControlSnapshot published_{};
    std::shared_ptr<const TruckConfiguration> truck_{};
    std::uint64_t published_timestamp_ns_{};
    std::uint64_t speed_observed_ns_{};
    std::uint64_t published_speed_ns_{};
    std::uint64_t placement_observed_ns_{};
    std::array<std::uint64_t, 6> control_axis_observations_{};
    bool collecting_control_axes_{};
    // Highest clock sampled in this SDK session, including callbacks awaiting publication.
    std::uint64_t observation_clock_floor_ns_{};
};

TelemetryPlugin& GlobalTelemetryPlugin() noexcept;

} // namespace ets2ap::plugin
