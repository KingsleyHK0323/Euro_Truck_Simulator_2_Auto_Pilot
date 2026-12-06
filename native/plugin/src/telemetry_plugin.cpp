// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_native_axes
// Edited by: OpenAI-Codex_Source_Code
// Edited by: OpenAI-Codex_capture_resolution
#include "ets2ap/plugin/telemetry_plugin.h"

#include "ets2ap/telemetry/convert.h"

#include <eurotrucks2/scssdk_eut2.h>
#include <eurotrucks2/scssdk_telemetry_eut2.h>
#include <Windows.h>

#include <algorithm>
#include <cstring>
#include <string_view>
#include <utility>

namespace ets2ap::plugin {
namespace {
using namespace telemetry;

struct ChannelSpec { const char* name; scs_value_type_t type; bool each_frame = false; };
constexpr std::size_t kFirstControlAxis = 4;
constexpr std::array<ChannelSpec, 17> kChannels{{
    {SCS_TELEMETRY_TRUCK_CHANNEL_speed, SCS_VALUE_TYPE_float, true},
    {SCS_TELEMETRY_TRUCK_CHANNEL_engine_rpm, SCS_VALUE_TYPE_float},
    {SCS_TELEMETRY_TRUCK_CHANNEL_displayed_gear, SCS_VALUE_TYPE_s32},
    {SCS_TELEMETRY_TRUCK_CHANNEL_engine_gear, SCS_VALUE_TYPE_s32},
    {SCS_TELEMETRY_TRUCK_CHANNEL_input_steering, SCS_VALUE_TYPE_float, true},
    {SCS_TELEMETRY_TRUCK_CHANNEL_effective_steering, SCS_VALUE_TYPE_float, true},
    {SCS_TELEMETRY_TRUCK_CHANNEL_input_throttle, SCS_VALUE_TYPE_float, true},
    {SCS_TELEMETRY_TRUCK_CHANNEL_effective_throttle, SCS_VALUE_TYPE_float, true},
    {SCS_TELEMETRY_TRUCK_CHANNEL_input_brake, SCS_VALUE_TYPE_float, true},
    {SCS_TELEMETRY_TRUCK_CHANNEL_effective_brake, SCS_VALUE_TYPE_float, true},
    {SCS_TELEMETRY_TRUCK_CHANNEL_world_placement, SCS_VALUE_TYPE_dplacement, true},
    {SCS_TELEMETRY_TRUCK_CHANNEL_local_linear_velocity, SCS_VALUE_TYPE_fvector},
    {SCS_TELEMETRY_TRUCK_CHANNEL_local_angular_velocity, SCS_VALUE_TYPE_fvector},
    {SCS_TELEMETRY_TRUCK_CHANNEL_navigation_distance, SCS_VALUE_TYPE_float},
    {SCS_TELEMETRY_TRUCK_CHANNEL_navigation_time, SCS_VALUE_TYPE_float},
    {SCS_TELEMETRY_TRUCK_CHANNEL_navigation_speed_limit, SCS_VALUE_TYPE_float},
    {SCS_TELEMETRY_TRUCK_CHANNEL_cruise_control, SCS_VALUE_TYPE_float},
}};

std::optional<std::uint64_t> QpcNowNs() noexcept {
    LARGE_INTEGER ticks{};
    LARGE_INTEGER frequency{};
    if (!QueryPerformanceCounter(&ticks) || !QueryPerformanceFrequency(&frequency)) return std::nullopt;
    return QpcTicksToNs(ticks.QuadPart, frequency.QuadPart);
}

const char* MappingFailureReason(MappingError error) noexcept {
    switch (error) {
    case MappingError::TokenUnavailable: return "Telemetry mapping: token unavailable";
    case MappingError::SecuritySetupFailed: return "Telemetry mapping: security setup failed";
    case MappingError::SecurityMismatch: return "Telemetry mapping: security mismatch";
    case MappingError::MutexUnavailable: return "Telemetry mapping: writer mutex unavailable";
    case MappingError::MappingUnavailable: return "Telemetry mapping: mapping unavailable";
    case MappingError::ViewUnavailable: return "Telemetry mapping: view unavailable";
    case MappingError::ViewTooSmall: return "Telemetry mapping: view too small";
    case MappingError::ClockUnavailable: return "Telemetry mapping: clock unavailable";
    case MappingError::NotOpen: return "Telemetry mapping: not open";
    case MappingError::None: return "Telemetry mapping: unspecified failure";
    }
    return "Telemetry mapping: unspecified failure";
}

std::shared_ptr<const TruckConfiguration> ReadTruck(const scs_telemetry_configuration_t* config) {
    if (!config || !config->attributes) return {};
    const char* brand = nullptr;
    const char* model = nullptr;
    for (auto* attr = config->attributes; attr->name; ++attr) {
        const bool is_brand = std::strcmp(attr->name, SCS_TELEMETRY_CONFIG_ATTRIBUTE_brand_id) == 0;
        if (!is_brand && std::strcmp(attr->name, SCS_TELEMETRY_CONFIG_ATTRIBUTE_id) != 0) continue;
        auto& id = is_brand ? brand : model;
        if (id || attr->index != SCS_U32_NIL || attr->value.type != SCS_VALUE_TYPE_string ||
            !attr->value.value_string.value || !*attr->value.value_string.value) return {};
        id = attr->value.value_string.value;
        constexpr std::string_view identifier_chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_";
        for (char ch : std::string_view{id}) {
            if (identifier_chars.find(ch) == std::string_view::npos && (is_brand || ch != '.')) return {};
        }
    }
    if (!brand || !model) return {};
    return std::make_shared<const TruckConfiguration>(TruckConfiguration{brand, model});
}
} // namespace

void TelemetryPlugin::Log(scs_log_type_t type, const char* message) const {
    if (log_) log_(type, message);
}

scs_result_t TelemetryPlugin::Init(const scs_telemetry_init_params_v100_t* params,
                                   PluginOptions options) {
    if (!params || !params->common.game_id) return SCS_RESULT_invalid_parameter;
    if (mapping_) return SCS_RESULT_generic_error;
    log_ = params->common.log;
    if (std::strcmp(params->common.game_id, SCS_GAME_ID_EUT2) != 0) {
        Log(SCS_LOG_TYPE_error, "Unsupported game for ETS2 telemetry mapping");
        log_ = nullptr;
        return SCS_RESULT_unsupported;
    }
    options_ = std::move(options);
    if (!options_.now_ns) options_.now_ns = QpcNowNs;
    state_.Reset();
    placement_observed_ns_ = observation_clock_floor_ns_ = 0;
    collecting_control_axes_ = false;
    mapping_ = std::make_unique<TelemetryMapping>(options_.mapping_names);
    const auto created = mapping_->Create();
    if (!created) {
        Log(SCS_LOG_TYPE_error, MappingFailureReason(created.error));
        mapping_.reset();
        log_ = nullptr;
        return SCS_RESULT_generic_error;
    }

    constexpr std::array<scs_event_t, 5> events{{
        SCS_TELEMETRY_EVENT_paused, SCS_TELEMETRY_EVENT_started,
        SCS_TELEMETRY_EVENT_frame_start, SCS_TELEMETRY_EVENT_frame_end, SCS_TELEMETRY_EVENT_configuration}};
    if (!params->register_for_event || !params->register_for_channel) {
        Log(SCS_LOG_TYPE_error, "Telemetry SDK registration unavailable");
        Shutdown();
        return SCS_RESULT_generic_error;
    }
    for (const auto event : events) {
        if (params->register_for_event(event, &OnEvent, this) != SCS_RESULT_ok) {
            Log(SCS_LOG_TYPE_error, "Telemetry event registration failed");
            Shutdown();
            return SCS_RESULT_generic_error;
        }
    }
    for (std::size_t i = 0; i < kChannels.size(); ++i) {
        channel_contexts_[i] = {this, i};
        const auto& channel = kChannels[i];
        const auto flags = SCS_TELEMETRY_CHANNEL_FLAG_no_value |
            (channel.each_frame ? SCS_TELEMETRY_CHANNEL_FLAG_each_frame : 0U);
        if (params->register_for_channel(channel.name, SCS_U32_NIL, channel.type,
                flags, &OnChannel, &channel_contexts_[i]) != SCS_RESULT_ok) {
            Log(SCS_LOG_TYPE_warning, "Telemetry channel registration failed");
        }
    }
    return SCS_RESULT_ok;
}

std::uint64_t TelemetryPlugin::ReadChannelClock() const noexcept {
    try { return options_.now_ns().value_or(0); }
    catch (...) { return 0; }
}

bool TelemetryPlugin::AcceptObservationClock(std::uint64_t timestamp_ns) noexcept {
    if (!timestamp_ns || timestamp_ns < observation_clock_floor_ns_) {
        collecting_control_axes_ = false;
        placement_observed_ns_ = 0;
        return false;
    }
    observation_clock_floor_ns_ = timestamp_ns;
    return true;
}

void TelemetryPlugin::Publish(bool frame_end) {
    const bool completed_frame = std::exchange(collecting_control_axes_, false) && frame_end;
    if (!mapping_) return;
    const auto timestamp = options_.now_ns();
    if (!timestamp || *timestamp == 0) {
        { const std::lock_guard lock(control_mutex_); published_ = {}; }
        placement_observed_ns_ = 0;
        speed_observed_ns_ = 0;
        Log(SCS_LOG_TYPE_error, "Telemetry clock unavailable");
        return;
    }
    auto sample = state_.Build(*timestamp);
    const bool clock_valid = AcceptObservationClock(*timestamp);
    if (!clock_valid || sample.paused != 0)
        placement_observed_ns_ = 0;
    sample.placement_observed_ns = placement_observed_ns_;
    if (completed_frame && clock_valid && sample.paused == 0 &&
        (sample.validity_flags & kControlAxesValidityMask) == kControlAxesValidityMask) {
        // A missing SDK callback leaves a zero, even if the cached axis value is valid.
        sample.control_axes_observed_ns = *std::min_element(control_axis_observations_.begin(),
                                                           control_axis_observations_.end());
    }
    if (!mapping_->Publish(sample)) {
        { const std::lock_guard lock(control_mutex_); published_ = {}; }
        placement_observed_ns_ = 0;
        speed_observed_ns_ = 0;
        Log(SCS_LOG_TYPE_error, "Telemetry publication failed");
        return;
    }
    const auto valid = [&](ValidityBits bit) {
        return (sample.validity_flags & static_cast<std::uint32_t>(bit)) != 0;
    };
    const std::lock_guard lock(control_mutex_);
    published_ = {};
    if (!clock_valid || sample.timestamp_ns < published_timestamp_ns_) {
        speed_observed_ns_ = 0;
        return;
    }
    if (speed_observed_ns_ > sample.timestamp_ns ||
        (speed_observed_ns_ && speed_observed_ns_ < published_speed_ns_))
        speed_observed_ns_ = 0;
    published_timestamp_ns_ = sample.timestamp_ns;
    published_.truck = truck_;
    published_.paused = valid(ValidityBits::Paused) && sample.paused != 0;
    published_.fresh = valid(ValidityBits::Paused) && !published_.paused;
    published_.speed_limit_available = valid(ValidityBits::SpeedLimit);
    published_speed_ns_ = speed_observed_ns_;
    if (valid(ValidityBits::Speed) && speed_observed_ns_) {
        published_.speed_mps = sample.speed_mps;
    }
}

TelemetryControlSnapshot TelemetryPlugin::ControlSnapshot(std::uint64_t now_ns) const noexcept {
    const std::lock_guard lock(control_mutex_);
    auto result = published_;
    result.fresh = result.fresh && published_timestamp_ns_ <= now_ns &&
        now_ns - published_timestamp_ns_ <= 250'000'000ULL;
    if (!result.fresh || published_speed_ns_ > now_ns || now_ns - published_speed_ns_ > 250'000'000ULL)
        result.speed_mps.reset();
    return result;
}

void TelemetryPlugin::InvalidateTruck() {
    truck_.reset();
    collecting_control_axes_ = false;
    placement_observed_ns_ = 0;
    speed_observed_ns_ = 0;
    {
        const std::lock_guard lock(control_mutex_);
        published_ = {};
    }
    // The host reads telemetry while holding its operation mutex. Notify outside control_mutex_.
    if (options_.invalidate_truck_commands) options_.invalidate_truck_commands();
}

void TelemetryPlugin::HandleEvent(scs_event_t event, const void* info) {
    switch (event) {
    case SCS_TELEMETRY_EVENT_paused:
        placement_observed_ns_ = speed_observed_ns_ = 0; state_.SetPaused(true); Publish(); break;
    case SCS_TELEMETRY_EVENT_started:
        placement_observed_ns_ = 0; state_.SetPaused(false); Publish(); break;
    case SCS_TELEMETRY_EVENT_frame_start:
        control_axis_observations_.fill(0);
        collecting_control_axes_ = true;
        break;
    case SCS_TELEMETRY_EVENT_frame_end: Publish(true); break;
    case SCS_TELEMETRY_EVENT_configuration: {
        placement_observed_ns_ = 0;
        const auto* config = static_cast<const scs_telemetry_configuration_t*>(info);
        if (!config || !config->id || !*config->id || std::strcmp(config->id, SCS_TELEMETRY_CONFIG_truck) == 0) {
            InvalidateTruck();
            if (config && config->id && *config->id) truck_ = ReadTruck(config);
        }
        speed_observed_ns_ = 0; state_.Reset(); Publish(); break;
    }
    default: break;
    }
}

SCSAPI_VOID TelemetryPlugin::OnEvent(scs_event_t event, const void* info, scs_context_t context) {
    auto* plugin = static_cast<TelemetryPlugin*>(context);
    if (!plugin) return;
    try { plugin->HandleEvent(event, info); }
    catch (...) {
        try { plugin->Log(SCS_LOG_TYPE_error, "Telemetry event callback failed"); } catch (...) {}
        try { plugin->Shutdown(); } catch (...) {}
    }
}

void TelemetryPlugin::HandleChannel(std::size_t index, const scs_value_t* value) noexcept {
    if (index >= kChannels.size()) return;
    if (value && value->type != kChannels[index].type) value = nullptr;
    const float* f = value ? &value->value_float.value : nullptr;
    const std::int32_t* i = value ? &value->value_s32.value : nullptr;
    switch (index) {
    case 0:
        state_.SetSpeed(f);
        speed_observed_ns_ = f ? ReadChannelClock() : 0;
        if (f && !AcceptObservationClock(speed_observed_ns_)) speed_observed_ns_ = 0;
        break;
    case 1: state_.SetEngineRpm(f); break;
    case 2: state_.SetDisplayedGear(i); break;
    case 3: state_.SetEngineGear(i); break;
    case 4: state_.SetInputSteering(f); break;
    case 5: state_.SetEffectiveSteering(f); break;
    case 6: state_.SetInputThrottle(f); break;
    case 7: state_.SetEffectiveThrottle(f); break;
    case 8: state_.SetInputBrake(f); break;
    case 9: state_.SetEffectiveBrake(f); break;
    case 10: {
        const auto& p = value ? value->value_dplacement : scs_value_dplacement_t{};
        const WorldPlacement converted{p.position.x, p.position.y, p.position.z,
            p.orientation.heading, p.orientation.pitch, p.orientation.roll};
        placement_observed_ns_ = 0;
        if (state_.SetWorldPlacement(value ? &converted : nullptr)) {
            const auto observed = ReadChannelClock();
            if (AcceptObservationClock(observed)) placement_observed_ns_ = observed;
        }
        break;
    }
    case 11: case 12: {
        const auto& v = value ? value->value_fvector : scs_value_fvector_t{};
        const Float3 converted{v.x, v.y, v.z};
        if (index == 11) state_.SetLocalLinearVelocity(value ? &converted : nullptr);
        else state_.SetLocalAngularVelocity(value ? &converted : nullptr);
        break;
    }
    case 13: state_.SetNavigationDistance(f); break;
    case 14: state_.SetNavigationTime(f); break;
    case 15: state_.SetNavigationSpeedLimit(f); break;
    case 16: state_.SetCruiseControl(f); break;
    default: break;
    }
    if (collecting_control_axes_ && index >= kFirstControlAxis &&
        index < kFirstControlAxis + control_axis_observations_.size()) {
        const auto observed = f ? ReadChannelClock() : 0;
        control_axis_observations_[index - kFirstControlAxis] =
            f && AcceptObservationClock(observed) ? observed : 0;
    }
}

SCSAPI_VOID TelemetryPlugin::OnChannel(scs_string_t, scs_u32_t, const scs_value_t* value,
                                        scs_context_t context) {
    const auto* channel = static_cast<const ChannelContext*>(context);
    if (channel && channel->plugin) channel->plugin->HandleChannel(channel->index, value);
}

void TelemetryPlugin::Shutdown() {
    if (!mapping_) { log_ = nullptr; return; }
    InvalidateTruck();
    state_.Reset();
    try { Publish(); } catch (...) {
        // A failed clock/log cannot leave the writer mutex held.
    }
    mapping_->Close();
    mapping_.reset();
    const std::lock_guard lock(control_mutex_);
    published_ = {};
    published_timestamp_ns_ = speed_observed_ns_ = published_speed_ns_ = 0;
    log_ = nullptr;
}

TelemetryPlugin& GlobalTelemetryPlugin() noexcept {
    static TelemetryPlugin plugin;
    return plugin;
}

} // namespace ets2ap::plugin
