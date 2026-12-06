// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_native_axes
// Edited by: OpenAI-Codex_Source_Code
// Edited by: OpenAI-Codex_capture_resolution
#include "ets2ap/plugin/telemetry_plugin.h"
#include "ets2ap/plugin/input_plugin.h"
#include "ets2ap/plugin/control_host.h"
#include "ets2ap/telemetry/seqlock.h"
#include "ets2ap/test/test_framework.h"

#include <eurotrucks2/scssdk_eut2.h>
#include <scssdk_input.h>
#include <eurotrucks2/scssdk_telemetry_eut2.h>
#include <windows.h>

#include <algorithm>
#include <array>
#include <atomic>
#include <cmath>
#include <cstdint>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace {
using namespace ets2ap::telemetry;
using ets2ap::plugin::InputPlugin;
using ets2ap::plugin::InputPluginOptions;
using ets2ap::plugin::PluginOptions;
using ets2ap::plugin::TelemetryPlugin;

constexpr std::array<const char*, 6> kControlAxisChannels{{
    SCS_TELEMETRY_TRUCK_CHANNEL_input_steering, SCS_TELEMETRY_TRUCK_CHANNEL_effective_steering,
    SCS_TELEMETRY_TRUCK_CHANNEL_input_throttle, SCS_TELEMETRY_TRUCK_CHANNEL_effective_throttle,
    SCS_TELEMETRY_TRUCK_CHANNEL_input_brake, SCS_TELEMETRY_TRUCK_CHANNEL_effective_brake}};

struct EventRegistration {
  scs_event_t event;
  scs_telemetry_event_callback_t callback;
  scs_context_t context;
};
struct ChannelRegistration {
  std::string name;
  scs_u32_t index;
  scs_value_type_t type;
  scs_u32_t flags;
  scs_telemetry_channel_callback_t callback;
  scs_context_t context;
};

class FakeSdk {
 public:
  explicit FakeSdk(const char* game_id = SCS_GAME_ID_EUT2) {
    active_ = this;
    params_.common.game_name = "Test game";
    params_.common.game_id = game_id;
    params_.common.log = &Log;
    params_.register_for_event = &RegisterEvent;
    params_.register_for_channel = &RegisterChannel;
  }
  ~FakeSdk() { if (active_ == this) active_ = nullptr; }
  FakeSdk(const FakeSdk&) = delete;
  FakeSdk& operator=(const FakeSdk&) = delete;

  const scs_telemetry_init_params_v100_t* params() const { return &params_; }
  void Emit(scs_event_t event, const void* info = nullptr) const {
    for (const auto& item : events) {
      if (item.event == event) item.callback(event, info, item.context);
    }
  }
  void Emit(const char* name, const scs_value_t* value) const {
    for (const auto& item : channels) {
      if (item.name == name) {
        item.callback(name, SCS_U32_NIL, value, item.context);
        return;
      }
    }
    throw std::runtime_error("channel was not registered");
  }
  bool HasChannel(const char* name, scs_value_type_t type) const {
    for (const auto& item : channels) if (item.name == name && item.type == type) return true;
    return false;
  }
  std::vector<EventRegistration> events;
  std::vector<ChannelRegistration> channels;
  std::vector<std::string> logs;
  bool throw_on_log = false;
  const char* fail_channel = nullptr;

 private:
  static SCSAPI_VOID Log(scs_log_type_t, scs_string_t message) {
    if (!active_) return;
    if (active_->throw_on_log) throw std::runtime_error("injected log failure");
    active_->logs.emplace_back(message ? message : "");
  }
  static SCSAPI_RESULT RegisterEvent(scs_event_t event, scs_telemetry_event_callback_t callback,
                                    scs_context_t context) {
    active_->events.push_back({event, callback, context});
    return SCS_RESULT_ok;
  }
  static SCSAPI_RESULT RegisterChannel(scs_string_t name, scs_u32_t index,
                                      scs_value_type_t type, scs_u32_t flags,
                                      scs_telemetry_channel_callback_t callback, scs_context_t context) {
    if (active_->fail_channel && std::string(name) == active_->fail_channel) return SCS_RESULT_not_found;
    active_->channels.push_back({name, index, type, flags, callback, context});
    return SCS_RESULT_ok;
  }
  scs_telemetry_init_params_v100_t params_{};
  static inline FakeSdk* active_ = nullptr;
};

struct InputRegistration {
  scs_input_device_t device{};
  std::vector<scs_input_device_input_t> inputs;
};

class FakeInputSdk {
 public:
  FakeInputSdk() {
    active_ = this;
    params_.common.game_name = "Test game";
    params_.common.game_id = SCS_GAME_ID_EUT2;
    params_.register_device = &RegisterDevice;
    params_.common.log = &Log;
  }
  ~FakeInputSdk() { if (active_ == this) active_ = nullptr; }
  FakeInputSdk(const FakeInputSdk&) = delete;
  FakeInputSdk& operator=(const FakeInputSdk&) = delete;

  const scs_input_init_params_v100_t* params() const { return &params_; }
  InputRegistration registration;
  std::string last_log;
  scs_result_t result = SCS_RESULT_ok;

 private:
  static SCSAPI_VOID Log(scs_log_type_t, scs_string_t message) {
    if (active_) active_->last_log = message ? message : "";
  }
  static SCSAPI_RESULT RegisterDevice(const scs_input_device_t* device) {
    if (!active_ || !device) return SCS_RESULT_generic_error;
    active_->registration.device = *device;
    active_->registration.inputs.assign(device->inputs, device->inputs + device->input_count);
    active_->registration.device.inputs = active_->registration.inputs.data();
    if (active_->result == SCS_RESULT_ok && device->input_active_callback)
      device->input_active_callback(1, device->callback_context);
    return active_->result;
  }
  scs_input_init_params_v100_t params_{};
  static inline FakeInputSdk* active_ = nullptr;
};

MappingNames UniqueNames() {
  static std::atomic<unsigned> counter{0};
  const auto suffix = std::to_wstring(GetCurrentProcessId()) + L"_" +
                      std::to_wstring(counter.fetch_add(1));
  return {L"Local\\ETS2AP_S5_plugin_" + suffix,
          L"Local\\ETS2AP_S5_plugin_" + suffix + L".lock"};
}
PluginOptions Options(const MappingNames& names) {
  PluginOptions options{};
  options.mapping_names = names;
  options.now_ns = [] { return std::optional<std::uint64_t>{1234567890ULL}; };
  return options;
}
TelemetryV1 Snapshot(const MappingNames& names) {
  ReadOnlyMapping reader{names};
  if (!reader.OpenReadOnly()) throw std::runtime_error("reader open failed");
  TelemetryV1 snapshot{};
  if (TryReadSnapshot(reader.data(), reader.size(), &snapshot) != ReadStatus::Ok)
    throw std::runtime_error("reader snapshot failed");
  return snapshot;
}
scs_value_t FloatValue(float value) {
  scs_value_t result{};
  result.type = SCS_VALUE_TYPE_float;
  result.value_float.value = value;
  return result;
}
scs_value_t GearValue(std::int32_t value) {
  scs_value_t result{};
  result.type = SCS_VALUE_TYPE_s32;
  result.value_s32.value = value;
  return result;
}
scs_value_t VectorValue(float x, float y, float z) {
  scs_value_t result{};
  result.type = SCS_VALUE_TYPE_fvector;
  result.value_fvector = {x, y, z};
  return result;
}
scs_value_t PlacementValue(double x, double y, double z, float heading, float pitch, float roll) {
  scs_value_t result{};
  result.type = SCS_VALUE_TYPE_dplacement;
  result.value_dplacement.position = {x, y, z};
  result.value_dplacement.orientation = {heading, pitch, roll};
  return result;
}

ETS2AP_TEST(InitAcceptsEts2RejectsAtsAndUnsupportedSdkVersion) {
  const auto names = UniqueNames();
  FakeSdk ets2;
  TelemetryPlugin plugin;
  CHECK_EQ(plugin.Init(ets2.params(), Options(names)), SCS_RESULT_ok);
  CHECK(Snapshot(names).validity_flags == 0);
  plugin.Shutdown();

  FakeSdk ats{"ats"};
  TelemetryPlugin other;
  const auto ats_names = UniqueNames();
  CHECK_EQ(other.Init(ats.params(), Options(ats_names)), SCS_RESULT_unsupported);
  ReadOnlyMapping absent{ats_names};
  CHECK(!absent.OpenReadOnly());
  CHECK_EQ(scs_telemetry_init(0xFFFFFFFFu,
           reinterpret_cast<const scs_telemetry_init_params_t*>(ats.params())), SCS_RESULT_unsupported);
}

ETS2AP_TEST(RegistersExactlyFiveEventsAndSeventeenTypedChannels) {
  const auto names = UniqueNames();
  FakeSdk sdk;
  TelemetryPlugin plugin;
  CHECK_EQ(plugin.Init(sdk.params(), Options(names)), SCS_RESULT_ok);
  CHECK_EQ(sdk.events.size(), std::size_t{5});
  const std::array<scs_event_t, 5> expected_events = {
      SCS_TELEMETRY_EVENT_paused, SCS_TELEMETRY_EVENT_started,
      SCS_TELEMETRY_EVENT_frame_start, SCS_TELEMETRY_EVENT_frame_end, SCS_TELEMETRY_EVENT_configuration};
  for (auto event : expected_events) {
    std::size_t count = 0;
    for (const auto& item : sdk.events) if (item.event == event) ++count;
    CHECK_EQ(count, std::size_t{1});
  }
  CHECK_EQ(sdk.channels.size(), std::size_t{17});
  const std::array<std::pair<const char*, scs_value_type_t>, 17> expected_channels = {{
      {SCS_TELEMETRY_TRUCK_CHANNEL_speed, SCS_VALUE_TYPE_float},
      {SCS_TELEMETRY_TRUCK_CHANNEL_engine_rpm, SCS_VALUE_TYPE_float},
      {SCS_TELEMETRY_TRUCK_CHANNEL_displayed_gear, SCS_VALUE_TYPE_s32},
      {SCS_TELEMETRY_TRUCK_CHANNEL_engine_gear, SCS_VALUE_TYPE_s32},
      {SCS_TELEMETRY_TRUCK_CHANNEL_input_steering, SCS_VALUE_TYPE_float},
      {SCS_TELEMETRY_TRUCK_CHANNEL_effective_steering, SCS_VALUE_TYPE_float},
      {SCS_TELEMETRY_TRUCK_CHANNEL_input_throttle, SCS_VALUE_TYPE_float},
      {SCS_TELEMETRY_TRUCK_CHANNEL_effective_throttle, SCS_VALUE_TYPE_float},
      {SCS_TELEMETRY_TRUCK_CHANNEL_input_brake, SCS_VALUE_TYPE_float},
      {SCS_TELEMETRY_TRUCK_CHANNEL_effective_brake, SCS_VALUE_TYPE_float},
      {SCS_TELEMETRY_TRUCK_CHANNEL_world_placement, SCS_VALUE_TYPE_dplacement},
      {SCS_TELEMETRY_TRUCK_CHANNEL_local_linear_velocity, SCS_VALUE_TYPE_fvector},
      {SCS_TELEMETRY_TRUCK_CHANNEL_local_angular_velocity, SCS_VALUE_TYPE_fvector},
      {SCS_TELEMETRY_TRUCK_CHANNEL_navigation_distance, SCS_VALUE_TYPE_float},
      {SCS_TELEMETRY_TRUCK_CHANNEL_navigation_time, SCS_VALUE_TYPE_float},
      {SCS_TELEMETRY_TRUCK_CHANNEL_navigation_speed_limit, SCS_VALUE_TYPE_float},
      {SCS_TELEMETRY_TRUCK_CHANNEL_cruise_control, SCS_VALUE_TYPE_float}}};
  for (const auto& [name, type] : expected_channels) CHECK(sdk.HasChannel(name, type));
  for (const auto& item : sdk.channels) {
    CHECK_EQ(item.index, SCS_U32_NIL);
    const bool is_axis = std::find(kControlAxisChannels.begin(), kControlAxisChannels.end(), item.name) !=
                         kControlAxisChannels.end();
    const bool each_frame = is_axis || item.name == SCS_TELEMETRY_TRUCK_CHANNEL_speed ||
                            item.name == SCS_TELEMETRY_TRUCK_CHANNEL_world_placement;
    const auto expected_flags = SCS_TELEMETRY_CHANNEL_FLAG_no_value |
        (each_frame ? SCS_TELEMETRY_CHANNEL_FLAG_each_frame : 0U);
    CHECK_EQ(item.flags, expected_flags);
  }
  plugin.Shutdown();
}

ETS2AP_TEST(RoundTripAllChannelsAndUnitConversions) {
  const auto names = UniqueNames();
  FakeSdk sdk;
  TelemetryPlugin plugin;
  CHECK_EQ(plugin.Init(sdk.params(), Options(names)), SCS_RESULT_ok);
  const std::array<std::pair<const char*, scs_value_t>, 17> values = {{
      {SCS_TELEMETRY_TRUCK_CHANNEL_speed, FloatValue(-1.25f)},
      {SCS_TELEMETRY_TRUCK_CHANNEL_engine_rpm, FloatValue(3000.0f)},
      {SCS_TELEMETRY_TRUCK_CHANNEL_displayed_gear, GearValue(6)},
      {SCS_TELEMETRY_TRUCK_CHANNEL_engine_gear, GearValue(5)},
      {SCS_TELEMETRY_TRUCK_CHANNEL_input_steering, FloatValue(0.5f)},
      {SCS_TELEMETRY_TRUCK_CHANNEL_effective_steering, FloatValue(0.25f)},
      {SCS_TELEMETRY_TRUCK_CHANNEL_input_throttle, FloatValue(0.75f)},
      {SCS_TELEMETRY_TRUCK_CHANNEL_effective_throttle, FloatValue(0.5f)},
      {SCS_TELEMETRY_TRUCK_CHANNEL_input_brake, FloatValue(0.125f)},
      {SCS_TELEMETRY_TRUCK_CHANNEL_effective_brake, FloatValue(0.25f)},
      {SCS_TELEMETRY_TRUCK_CHANNEL_world_placement, PlacementValue(10, 20, 30, 0.25f, 0.125f, -0.25f)},
      {SCS_TELEMETRY_TRUCK_CHANNEL_local_linear_velocity, VectorValue(1, 2, 3)},
      {SCS_TELEMETRY_TRUCK_CHANNEL_local_angular_velocity, VectorValue(0.5f, 0.25f, -0.25f)},
      {SCS_TELEMETRY_TRUCK_CHANNEL_navigation_distance, FloatValue(500)},
      {SCS_TELEMETRY_TRUCK_CHANNEL_navigation_time, FloatValue(30)},
      {SCS_TELEMETRY_TRUCK_CHANNEL_navigation_speed_limit, FloatValue(25)},
      {SCS_TELEMETRY_TRUCK_CHANNEL_cruise_control, FloatValue(20)}}};
  for (const auto& [name, value] : values) sdk.Emit(name, &value);
  sdk.Emit(SCS_TELEMETRY_EVENT_frame_end);
  const auto snapshot = Snapshot(names);
  CHECK_EQ(snapshot.validity_flags, kKnownValidityMask & ~std::uint32_t{1});
  CHECK_EQ(snapshot.timestamp_ns, 1234567890ULL);
  CHECK_EQ(snapshot.moving_backward, std::uint8_t{1});
  CHECK_NEAR(snapshot.speed_mps, 1.25, 1e-10);
  CHECK_NEAR(snapshot.engine_speed_rad_s, 100.0 * 3.14159265358979323846, 1e-8);
  CHECK_EQ(snapshot.gear_displayed, 6);
  CHECK_EQ(snapshot.gear_engine, 5);
  CHECK_NEAR(snapshot.steering_input, 0.5, 1e-10);
  CHECK_NEAR(snapshot.steering_effective, 0.25, 1e-10);
  CHECK_NEAR(snapshot.throttle_input, 0.75, 1e-10);
  CHECK_NEAR(snapshot.throttle_effective, 0.5, 1e-10);
  CHECK_NEAR(snapshot.brake_input, 0.125, 1e-10);
  CHECK_NEAR(snapshot.brake_effective, 0.25, 1e-10);
  CHECK_NEAR(snapshot.world_x_m, 10, 1e-10);
  CHECK_NEAR(snapshot.world_y_m, 20, 1e-10);
  CHECK_NEAR(snapshot.world_z_m, 30, 1e-10);
  CHECK_NEAR(snapshot.heading_rad, 3.14159265358979323846 / 2, 1e-8);
  CHECK_NEAR(snapshot.pitch_rad, 3.14159265358979323846 / 4, 1e-8);
  CHECK_NEAR(snapshot.roll_rad, -3.14159265358979323846 / 2, 1e-8);
  CHECK_NEAR(snapshot.linear_velocity_local_x_mps, 1, 1e-10);
  CHECK_NEAR(snapshot.linear_velocity_local_y_mps, 2, 1e-10);
  CHECK_NEAR(snapshot.linear_velocity_local_z_mps, 3, 1e-10);
  CHECK_NEAR(snapshot.angular_velocity_local_x_rad_s, 3.14159265358979323846, 1e-8);
  CHECK_NEAR(snapshot.angular_velocity_local_y_rad_s, 3.14159265358979323846 / 2, 1e-8);
  CHECK_NEAR(snapshot.angular_velocity_local_z_rad_s, -3.14159265358979323846 / 2, 1e-8);
  CHECK_NEAR(snapshot.navigation_distance_m, 500, 1e-10);
  CHECK_NEAR(snapshot.navigation_time_s, 30, 1e-10);
  CHECK_NEAR(snapshot.speed_limit_mps, 25, 1e-10);
  CHECK_NEAR(snapshot.cruise_speed_mps, 20, 1e-10);
  plugin.Shutdown();
}

ETS2AP_TEST(NullAndWrongTypeClearGroupUntilRecovery) {
  const auto names = UniqueNames();
  FakeSdk sdk;
  TelemetryPlugin plugin;
  CHECK_EQ(plugin.Init(sdk.params(), Options(names)), SCS_RESULT_ok);
  const auto steering = FloatValue(0.5f);
  const auto effective = FloatValue(0.25f);
  sdk.Emit(SCS_TELEMETRY_TRUCK_CHANNEL_input_steering, &steering);
  sdk.Emit(SCS_TELEMETRY_TRUCK_CHANNEL_effective_steering, &effective);
  sdk.Emit(SCS_TELEMETRY_EVENT_frame_end);
  CHECK((Snapshot(names).validity_flags & (1u << 4)) != 0);
  sdk.Emit(SCS_TELEMETRY_TRUCK_CHANNEL_input_steering, nullptr);
  sdk.Emit(SCS_TELEMETRY_EVENT_frame_end);
  const auto absent = Snapshot(names);
  CHECK((absent.validity_flags & (1u << 4)) == 0);
  CHECK_EQ(absent.steering_input, 0.0);
  CHECK_EQ(absent.steering_effective, 0.0);
  sdk.Emit(SCS_TELEMETRY_TRUCK_CHANNEL_input_steering, &steering);
  sdk.Emit(SCS_TELEMETRY_EVENT_frame_end);
  CHECK((Snapshot(names).validity_flags & (1u << 4)) != 0);
  const auto wrong_type = GearValue(2);
  sdk.Emit(SCS_TELEMETRY_TRUCK_CHANNEL_input_steering, &wrong_type);
  sdk.Emit(SCS_TELEMETRY_EVENT_frame_end);
  CHECK((Snapshot(names).validity_flags & (1u << 4)) == 0);
  plugin.Shutdown();
}

ETS2AP_TEST(PausedAndStartedPublishWithoutFrameEnd) {
  const auto names = UniqueNames();
  FakeSdk sdk;
  TelemetryPlugin plugin;
  CHECK_EQ(plugin.Init(sdk.params(), Options(names)), SCS_RESULT_ok);
  sdk.Emit(SCS_TELEMETRY_EVENT_paused);
  const auto paused = Snapshot(names);
  CHECK((paused.validity_flags & 1u) != 0);
  CHECK_EQ(paused.paused, std::uint8_t{1});
  sdk.Emit(SCS_TELEMETRY_EVENT_started);
  const auto started = Snapshot(names);
  CHECK((started.validity_flags & 1u) != 0);
  CHECK_EQ(started.paused, std::uint8_t{0});
  CHECK(started.sequence > paused.sequence);
  plugin.Shutdown();
}

ETS2AP_TEST(ControlSnapshotRequiresFreshUnpausedTelemetryAndSpeedLimit) {
  const auto names = UniqueNames();
  FakeSdk sdk;
  TelemetryPlugin plugin;
  CHECK_EQ(plugin.Init(sdk.params(), Options(names)), SCS_RESULT_ok);
  sdk.Emit(SCS_TELEMETRY_EVENT_paused);
  const auto speed_limit = FloatValue(20.0f);
  sdk.Emit(SCS_TELEMETRY_TRUCK_CHANNEL_navigation_speed_limit, &speed_limit);
  sdk.Emit(SCS_TELEMETRY_EVENT_frame_end);

  auto safety = plugin.ControlSnapshot(1234567890ULL);
  CHECK(!safety.fresh);
  CHECK(safety.paused);
  CHECK(safety.speed_limit_available);

  sdk.Emit(SCS_TELEMETRY_EVENT_started);
  safety = plugin.ControlSnapshot(1234567890ULL);
  CHECK(safety.fresh);
  CHECK(!safety.paused);
  CHECK(safety.speed_limit_available);
  safety = plugin.ControlSnapshot(1484567891ULL);
  CHECK(!safety.fresh);
  plugin.Shutdown();
}

// Edited by: OpenAI-Codex_native_readiness
ETS2AP_TEST(ControlSpeedExpiresEvenWhenOtherChannelsRefreshTheFrame) {
  FakeSdk sdk;
  TelemetryPlugin plugin;
  auto options = Options(UniqueNames());
  std::uint64_t now = 1'000'000'000ULL;
  options.now_ns = [&] { return std::optional{now}; };
  CHECK_EQ(plugin.Init(sdk.params(), std::move(options)), SCS_RESULT_ok);
  sdk.Emit(SCS_TELEMETRY_EVENT_started);
  CHECK(!plugin.ControlSnapshot(now).speed_mps.has_value());
  const auto speed = FloatValue(7.0f);
  sdk.Emit(SCS_TELEMETRY_TRUCK_CHANNEL_speed, &speed);
  sdk.Emit(SCS_TELEMETRY_EVENT_frame_end);
  CHECK_EQ(plugin.ControlSnapshot(now).speed_mps.value_or(-1.0), 7.0);
  now += 250'000'001ULL;
  sdk.Emit(SCS_TELEMETRY_EVENT_frame_end);
  CHECK(plugin.ControlSnapshot(now).fresh);
  CHECK(!plugin.ControlSnapshot(now).speed_mps.has_value());
  sdk.Emit(SCS_TELEMETRY_TRUCK_CHANNEL_speed, &speed);
  sdk.Emit(SCS_TELEMETRY_EVENT_frame_end);
  CHECK_EQ(plugin.ControlSnapshot(now).speed_mps.value_or(-1.0), 7.0);
  CHECK(!plugin.ControlSnapshot(now - 1).speed_mps.has_value());
  sdk.Emit(SCS_TELEMETRY_EVENT_paused);
  CHECK(!plugin.ControlSnapshot(now).speed_mps.has_value());
  sdk.Emit(SCS_TELEMETRY_EVENT_started);
  CHECK(!plugin.ControlSnapshot(now).speed_mps.has_value());
  plugin.Shutdown();
}

ETS2AP_TEST(ConfigurationEventClearsAllValidity) {
  const auto names = UniqueNames();
  FakeSdk sdk;
  TelemetryPlugin plugin;
  CHECK_EQ(plugin.Init(sdk.params(), Options(names)), SCS_RESULT_ok);
  sdk.Emit(SCS_TELEMETRY_EVENT_paused);
  auto speed = FloatValue(4);
  sdk.Emit(SCS_TELEMETRY_TRUCK_CHANNEL_speed, &speed);
  sdk.Emit(SCS_TELEMETRY_EVENT_frame_end);
  CHECK(Snapshot(names).validity_flags != 0);
  sdk.Emit(SCS_TELEMETRY_EVENT_configuration);
  const auto after = Snapshot(names);
  CHECK_EQ(after.validity_flags, 0u);
  CHECK_EQ(after.speed_mps, 0.0);
  CHECK_EQ(after.paused, std::uint8_t{0});
  plugin.Shutdown();
}

ETS2AP_TEST(ControlAxisTimeRequiresAllSixCallbacksInOneDrivingFrame) {
  const auto names = UniqueNames();
  FakeSdk sdk;
  TelemetryPlugin plugin;
  auto options = Options(names);
  std::uint64_t now = 100;
  options.now_ns = [&] { return std::optional{now}; };
  CHECK_EQ(plugin.Init(sdk.params(), std::move(options)), SCS_RESULT_ok);
  scs_telemetry_frame_start_t frame{};
  const auto begin = [&] { sdk.Emit(SCS_TELEMETRY_EVENT_frame_start, &frame); };
  const auto report = [&](std::size_t skip = kControlAxisChannels.size()) {
    const auto value = FloatValue(0.25f);
    for (std::size_t i = 0; i < kControlAxisChannels.size(); ++i) {
      if (i == skip) continue;
      ++now;
      sdk.Emit(kControlAxisChannels[i], &value);
    }
  };
  const auto finish = [&] {
    ++now;
    sdk.Emit(SCS_TELEMETRY_EVENT_frame_end);
    return Snapshot(names);
  };
  begin();
  report();
  CHECK_EQ(finish().control_axes_observed_ns, 0ULL); // Pause state is unknown.
  sdk.Emit(SCS_TELEMETRY_EVENT_started);
  report();
  CHECK_EQ(finish().control_axes_observed_ns, 0ULL); // No frame start.
  for (int i = 0; i < 2; ++i) {
    begin();
    const auto earliest = now + 1;
    report(); // Unchanged values with new callbacks are a new observation.
    CHECK_EQ(finish().control_axes_observed_ns, earliest);
    CHECK_EQ(finish().control_axes_observed_ns, 0ULL);
  }
  for (std::size_t skip = 0; skip < kControlAxisChannels.size(); ++skip) {
    begin();
    report(skip);
    const auto sample = finish();
    CHECK_EQ(sample.validity_flags & kControlAxesValidityMask, kControlAxesValidityMask);
    CHECK_EQ(sample.control_axes_observed_ns, 0ULL);
  }
  begin();
  report();
  begin(); // A missed frame end cannot contribute callbacks to the next frame.
  report(2);
  CHECK_EQ(finish().control_axes_observed_ns, 0ULL);
  const auto invalid = FloatValue(-0.5f);
  const auto wrong_type = GearValue(1);
  for (const auto* bad : std::array<const scs_value_t*, 3>{nullptr, &invalid, &wrong_type}) {
    begin();
    report();
    sdk.Emit(SCS_TELEMETRY_TRUCK_CHANNEL_input_brake, bad);
    CHECK_EQ(finish().control_axes_observed_ns, 0ULL);
  }
  for (const auto event : {SCS_TELEMETRY_EVENT_paused, SCS_TELEMETRY_EVENT_started,
                           SCS_TELEMETRY_EVENT_configuration}) {
    begin();
    report();
    sdk.Emit(event);
    CHECK_EQ(Snapshot(names).control_axes_observed_ns, 0ULL);
    report();
    CHECK_EQ(finish().control_axes_observed_ns, 0ULL);
    if (event == SCS_TELEMETRY_EVENT_paused || event == SCS_TELEMETRY_EVENT_configuration) {
      begin();
      report();
      const auto sample = finish();
      CHECK_EQ(sample.control_axes_observed_ns, 0ULL);
      const bool pause_known = (sample.validity_flags & static_cast<std::uint32_t>(ValidityBits::Paused)) != 0;
      CHECK(pause_known == (event == SCS_TELEMETRY_EVENT_paused));
    }
    sdk.Emit(SCS_TELEMETRY_EVENT_started);
  }
  plugin.Shutdown();
}

ETS2AP_TEST(ControlAxisClockMustProgressThroughPublication) {
  const auto names = UniqueNames();
  FakeSdk sdk;
  TelemetryPlugin plugin;
  auto options = Options(names);
  std::optional<std::uint64_t> now = 100;
  options.now_ns = [&] { return now; };
  CHECK_EQ(plugin.Init(sdk.params(), std::move(options)), SCS_RESULT_ok);
  sdk.Emit(SCS_TELEMETRY_EVENT_started);
  const auto value = FloatValue(0.5f);
  const auto observe = [&](std::optional<std::uint64_t> first, std::optional<std::uint64_t> second,
                           std::uint64_t rest, std::uint64_t published) {
    scs_telemetry_frame_start_t frame{};
    sdk.Emit(SCS_TELEMETRY_EVENT_frame_start, &frame);
    for (std::size_t i = 0; i < kControlAxisChannels.size(); ++i) {
      now = i == 0 ? first : (i == 1 ? second : std::optional{rest});
      sdk.Emit(kControlAxisChannels[i], &value);
    }
    now = published;
    sdk.Emit(SCS_TELEMETRY_EVENT_frame_end);
    return Snapshot(names).control_axes_observed_ns;
  };
  CHECK_EQ(observe(110, 120, 130, 140), 110ULL);
  CHECK_EQ(observe(150, std::nullopt, 160, 170), 0ULL);
  CHECK_EQ(observe(180, 0, 190, 200), 0ULL);
  CHECK_EQ(observe(210, 209, 220, 230), 0ULL);
  CHECK_EQ(observe(240, 250, 260, 251), 0ULL); // Publication before the last callback.
  CHECK_EQ(observe(259, 265, 270, 280), 0ULL); // The previous high-water clock survives.
  CHECK_EQ(observe(280, 280, 280, 280), 280ULL);
  plugin.Shutdown();
}

ETS2AP_TEST(RejectedSpeedOrPublicationClockCannotProvideSpeedForNativeControl) {
  const auto names = UniqueNames();
  FakeSdk sdk;
  TelemetryPlugin plugin;
  auto options = Options(names);
  std::uint64_t now = 100;
  options.now_ns = [&] { return std::optional{now}; };
  CHECK_EQ(plugin.Init(sdk.params(), std::move(options)), SCS_RESULT_ok);
  sdk.Emit(SCS_TELEMETRY_EVENT_started);
  const auto speed = FloatValue(7);
  const auto pose = PlacementValue(1, 1, 1, 0, 0, 0);
  const auto finish = [&](std::uint64_t stamp) {
    now = stamp;
    sdk.Emit(SCS_TELEMETRY_EVENT_frame_end);
    return plugin.ControlSnapshot(now);
  };
  now = 110;
  sdk.Emit(SCS_TELEMETRY_TRUCK_CHANNEL_speed, &speed);
  CHECK_EQ(finish(120).speed_mps.value_or(-1.0), 7.0);
  now = 140;
  sdk.Emit(SCS_TELEMETRY_TRUCK_CHANNEL_world_placement, &pose);
  now = 135; // Newer than the last speed and publication, but older than the position callback.
  sdk.Emit(SCS_TELEMETRY_TRUCK_CHANNEL_speed, &speed);
  CHECK(!finish(150).speed_mps.has_value());
  CHECK_EQ(Snapshot(names).placement_observed_ns, 0ULL);
  now = 160;
  sdk.Emit(SCS_TELEMETRY_TRUCK_CHANNEL_speed, &speed);
  CHECK_EQ(finish(160).speed_mps.value_or(-1.0), 7.0);
  scs_telemetry_frame_start_t frame{};
  sdk.Emit(SCS_TELEMETRY_EVENT_frame_start, &frame);
  now = 180;
  const auto axis = FloatValue(0.25f);
  sdk.Emit(SCS_TELEMETRY_TRUCK_CHANNEL_input_steering, &axis);
  const auto regressed = finish(170);
  CHECK(!regressed.fresh && !regressed.speed_mps);
  CHECK(!finish(190).speed_mps.has_value());
  now = 200;
  sdk.Emit(SCS_TELEMETRY_TRUCK_CHANNEL_speed, &speed);
  CHECK_EQ(finish(200).speed_mps.value_or(-1.0), 7.0);
  plugin.Shutdown();
}

ETS2AP_TEST(PlacementTimeComesFromTheSdkCallbackAndExpiresAcrossLifecycleChanges) {
  const auto names = UniqueNames();
  FakeSdk sdk;
  TelemetryPlugin plugin;
  std::uint64_t now = 100;
  auto options = Options(names);
  options.now_ns = [&] { return std::optional{now}; };
  CHECK_EQ(plugin.Init(sdk.params(), std::move(options)), SCS_RESULT_ok);
  const auto pose = PlacementValue(5, 6, 7, 0.25f, 0, 0);
  const auto observe = [&] { sdk.Emit(SCS_TELEMETRY_TRUCK_CHANNEL_world_placement, &pose); };
  const auto end_frame = [&] {
    sdk.Emit(SCS_TELEMETRY_EVENT_frame_end);
    return Snapshot(names);
  };
  sdk.Emit(SCS_TELEMETRY_EVENT_started);
  now = 110;
  observe();
  now = 120;
  auto snapshot = end_frame();
  CHECK_EQ(snapshot.world_x_m, 5.0);
  CHECK_EQ(snapshot.placement_observed_ns, 110ULL);
  CHECK_EQ(snapshot.timestamp_ns, 120ULL);
  now = 500;
  CHECK_EQ(end_frame().placement_observed_ns, 110ULL);
  observe(); // A newly reported, stationary pose is also an observation.
  CHECK_EQ(end_frame().placement_observed_ns, 500ULL);
  sdk.Emit(SCS_TELEMETRY_EVENT_paused);
  CHECK_EQ(Snapshot(names).placement_observed_ns, 0ULL);
  now = 510;
  observe();
  sdk.Emit(SCS_TELEMETRY_EVENT_started);
  CHECK_EQ(Snapshot(names).placement_observed_ns, 0ULL);
  CHECK_EQ(end_frame().placement_observed_ns, 0ULL);
  observe();
  CHECK_EQ(end_frame().placement_observed_ns, 510ULL);
  sdk.Emit(SCS_TELEMETRY_EVENT_configuration);
  CHECK_EQ(end_frame().placement_observed_ns, 0ULL);
  sdk.Emit(SCS_TELEMETRY_EVENT_started);
  CHECK_EQ(end_frame().placement_observed_ns, 0ULL);
  const auto invalid = PlacementValue(5, 6, 7, 0, 0.3f, 0);
  const auto wrong_type = FloatValue(3);
  const std::array<const scs_value_t*, 3> missing_values{{nullptr, &wrong_type, &invalid}};
  for (const auto* value : missing_values) {
    ++now;
    observe();
    CHECK_EQ(end_frame().placement_observed_ns, now);
    sdk.Emit(SCS_TELEMETRY_TRUCK_CHANNEL_world_placement, value);
    snapshot = end_frame();
    CHECK_EQ(snapshot.placement_observed_ns, 0ULL);
    CHECK_EQ(snapshot.validity_flags & static_cast<std::uint32_t>(ValidityBits::WorldPlacement), 0U);
  }
  plugin.Shutdown();
}

ETS2AP_TEST(PlacementClockFailureOrRegressionCannotRevalidateCachedCoordinates) {
  const auto names = UniqueNames();
  FakeSdk sdk;
  TelemetryPlugin plugin;
  auto options = Options(names);
  std::optional<std::uint64_t> now = 100;
  bool throw_clock = false;
  options.now_ns = [&] {
    if (throw_clock) throw std::runtime_error("injected placement clock failure");
    return now;
  };
  CHECK_EQ(plugin.Init(sdk.params(), std::move(options)), SCS_RESULT_ok);
  sdk.Emit(SCS_TELEMETRY_EVENT_started);
  const auto pose = PlacementValue(5, 6, 7, 0, 0, 0);
  const auto observe = [&] { sdk.Emit(SCS_TELEMETRY_TRUCK_CHANNEL_world_placement, &pose); };
  const auto publish_at = [&](std::uint64_t when) {
    now = when;
    sdk.Emit(SCS_TELEMETRY_EVENT_frame_end);
    return Snapshot(names).placement_observed_ns;
  };
  now = 110;
  observe();
  CHECK_EQ(publish_at(120), 110ULL);
  now = 115; // Callback clock is behind the last published frame.
  observe();
  CHECK_EQ(publish_at(130), 0ULL);
  now = 150;
  observe();
  now = 149; // Two callbacks in one frame must be ordered, too.
  observe();
  CHECK_EQ(publish_at(155), 0ULL);
  now = 190;
  observe();
  CHECK_EQ(publish_at(160), 0ULL);
  now = 165;
  observe();
  CHECK_EQ(publish_at(170), 0ULL);
  CHECK_EQ(publish_at(150), 0ULL); // A regressed snapshot also preserves the clock floor.
  now = 175;
  observe();
  CHECK_EQ(publish_at(180), 0ULL);
  CHECK_EQ(publish_at(200), 0ULL);
  now = 210;
  observe();
  CHECK_EQ(publish_at(220), 210ULL);
  CHECK_EQ(publish_at(215), 0ULL); // Behind the previous frame, but still after the callback.
  CHECK_EQ(publish_at(230), 0ULL);
  for (const auto bad : {std::optional<std::uint64_t>{}, std::optional<std::uint64_t>{0}}) {
    observe();
    CHECK_EQ(publish_at(230), 230ULL);
    now = bad;
    observe();
    CHECK_EQ(publish_at(230), 0ULL);
  }
  observe();
  throw_clock = true;
  observe();
  throw_clock = false;
  CHECK_EQ(publish_at(240), 0ULL);
  observe();
  CHECK_EQ(publish_at(250), 240ULL);
  now.reset();
  sdk.Emit(SCS_TELEMETRY_EVENT_frame_end); // A missing clock cannot publish a new frame.
  CHECK_EQ(Snapshot(names).timestamp_ns, 250ULL);
  CHECK_EQ(publish_at(260), 0ULL);
  observe();
  CHECK_EQ(publish_at(270), 260ULL);
  const auto speed = FloatValue(4);
  now = 300;
  sdk.Emit(SCS_TELEMETRY_TRUCK_CHANNEL_speed, &speed);
  now = 280;
  observe();
  CHECK_EQ(publish_at(310), 0ULL);
  CHECK_EQ(plugin.ControlSnapshot(310).speed_mps.value_or(-1.0), 4.0);
  observe();
  CHECK_EQ(publish_at(320), 310ULL);
  plugin.Shutdown();
}

ETS2AP_TEST(TruckConfigurationBindsFreshSpeedToOneSdkNotification) {
  FakeSdk sdk;
  TelemetryPlugin plugin;
  auto options = Options(UniqueNames());
  const auto now = *options.now_ns();
  unsigned revoked = 0;
  options.invalidate_truck_commands = [&] {
    ++revoked;
    CHECK(!plugin.ControlSnapshot(now).truck);
  };
  CHECK_EQ(plugin.Init(sdk.params(), options), SCS_RESULT_ok);
  std::array<scs_named_value_t, 4> attrs{};
  attrs[0].name = SCS_TELEMETRY_CONFIG_ATTRIBUTE_brand_id;
  attrs[1].name = SCS_TELEMETRY_CONFIG_ATTRIBUTE_id;
  for (std::size_t i = 0; i < 2; ++i) {
    attrs[i].index = SCS_U32_NIL;
    attrs[i].value.type = SCS_VALUE_TYPE_string;
  }
  attrs[0].value.value_string.value = "brand";
  attrs[1].value.value_string.value = "brand.model";
  scs_telemetry_configuration_t config{SCS_TELEMETRY_CONFIG_truck, attrs.data()};
  const auto notify = [&] { sdk.Emit(SCS_TELEMETRY_EVENT_configuration, &config); };
  notify();
  const auto first = plugin.ControlSnapshot(now).truck;
  CHECK(first && first->brand_id == "brand" && first->model_id == "brand.model");
  sdk.Emit(SCS_TELEMETRY_EVENT_started);
  const auto speed = FloatValue(4);
  sdk.Emit(SCS_TELEMETRY_TRUCK_CHANNEL_speed, &speed);
  sdk.Emit(SCS_TELEMETRY_EVENT_frame_end);
  CHECK_EQ(plugin.ControlSnapshot(now).speed_mps.value_or(-1.0), 4.0);
  notify();
  const auto second = plugin.ControlSnapshot(now);
  CHECK(second.truck && second.truck != first && !second.speed_mps);
  config.id = SCS_TELEMETRY_CONFIG_job;
  notify();
  CHECK(plugin.ControlSnapshot(now).truck == second.truck && revoked == 2);
  config.id = SCS_TELEMETRY_CONFIG_truck;
  attrs[1].value.value_string.value = "brand.other";
  notify();
  const auto other = plugin.ControlSnapshot(now).truck;
  CHECK(other && other->model_id == "brand.other");
  attrs[2] = attrs[1]; // Ambiguous duplicate scalar ID.
  notify();
  CHECK(!plugin.ControlSnapshot(now).truck);
  attrs[2] = {};
  attrs[1].value.type = SCS_VALUE_TYPE_float;
  notify();
  CHECK(!plugin.ControlSnapshot(now).truck);
  attrs[1].value.type = SCS_VALUE_TYPE_string;
  attrs[1].value.value_string.value = " ";
  notify();
  CHECK(!plugin.ControlSnapshot(now).truck);
  attrs[0] = {}; // The SDK's empty, sentinel-terminated attribute list removes the truck.
  notify();
  CHECK(!plugin.ControlSnapshot(now).truck && revoked == 7);
  plugin.Shutdown();
  CHECK(revoked == 8);
}

ETS2AP_TEST(ShutdownPublishesInvalidSnapshotAndAllowsReinit) {
  const auto names = UniqueNames();
  FakeSdk sdk;
  TelemetryPlugin plugin;
  CHECK_EQ(plugin.Init(sdk.params(), Options(names)), SCS_RESULT_ok);
  ReadOnlyMapping reader{names};
  CHECK(static_cast<bool>(reader.OpenReadOnly()));
  sdk.Emit(SCS_TELEMETRY_EVENT_paused);
  plugin.Shutdown();
  TelemetryV1 after{};
  CHECK_EQ(TryReadSnapshot(reader.data(), reader.size(), &after), ReadStatus::Ok);
  CHECK_EQ(after.validity_flags, 0u);
  reader.Close();
  CHECK_EQ(plugin.Init(sdk.params(), Options(names)), SCS_RESULT_ok);
  plugin.Shutdown();
}

ETS2AP_TEST(SecondPluginWriterIsRejected) {
  const auto names = UniqueNames();
  FakeSdk sdk;
  TelemetryPlugin first;
  TelemetryPlugin second;
  CHECK_EQ(first.Init(sdk.params(), Options(names)), SCS_RESULT_ok);
  CHECK_EQ(second.Init(sdk.params(), Options(names)), SCS_RESULT_generic_error);
  first.Shutdown();
  second.Shutdown();
}

ETS2AP_TEST(ExportCatchesLogExceptionWithoutTouchingMapping) {
  FakeSdk sdk{"ats"};
  sdk.throw_on_log = true;
  CHECK_EQ(scs_telemetry_init(SCS_TELEMETRY_VERSION_1_01,
           reinterpret_cast<const scs_telemetry_init_params_t*>(sdk.params())), SCS_RESULT_generic_error);
  scs_telemetry_shutdown();
}

ETS2AP_TEST(EventClockExceptionReleasesWriterOwnership) {
  const auto names = UniqueNames();
  FakeSdk sdk;
  TelemetryPlugin first;
  auto options = Options(names);
  options.now_ns = []() -> std::optional<std::uint64_t> {
    throw std::runtime_error("injected clock failure");
  };
  CHECK_EQ(first.Init(sdk.params(), options), SCS_RESULT_ok);
  sdk.Emit(SCS_TELEMETRY_EVENT_frame_end);
  TelemetryPlugin second;
  CHECK_EQ(second.Init(sdk.params(), Options(names)), SCS_RESULT_ok);
  second.Shutdown();
  first.Shutdown();
}

ETS2AP_TEST(InputPluginRegistersSemanticMixesWithoutPlayerBinding) {
  FakeInputSdk sdk;
  InputPlugin plugin;
  std::uint64_t now_ns = 1'000'000'000ULL;
  InputPluginOptions options{};
  options.now_ns = [&] { return std::optional<std::uint64_t>{now_ns}; };

  CHECK_EQ(plugin.Init(SCS_INPUT_VERSION_1_00, sdk.params(), options), SCS_RESULT_ok);
  CHECK_EQ(sdk.registration.device.type, SCS_INPUT_DEVICE_TYPE_semantical);
  CHECK_EQ(sdk.last_log, std::string("ETS2AP: registered SCS semantic inputs steering, aforward, abackward"));
  // Edited by: OpenAI-Codex_native_readiness
  const auto activity = sdk.registration.device.input_active_callback;
  CHECK(activity != nullptr);
  if (activity) {
    activity(1, sdk.registration.device.callback_context);
    CHECK_EQ(sdk.last_log, std::string("ETS2AP: SCS input device active"));
    activity(0, sdk.registration.device.callback_context);
    CHECK_EQ(sdk.last_log, std::string("ETS2AP: SCS input device inactive"));
    CHECK(!plugin.SetCommand({0.2f, 0.0f, 0.0f, true, now_ns}));
    activity(1, sdk.registration.device.callback_context);
  }
  CHECK_EQ(std::string(sdk.registration.device.name), std::string("ets2ap_autopilot"));
  CHECK_EQ(sdk.registration.inputs.size(), std::size_t{3});
  CHECK_EQ(std::string(sdk.registration.inputs[0].name), std::string("steering"));
  CHECK_EQ(std::string(sdk.registration.inputs[1].name), std::string("aforward"));
  CHECK_EQ(std::string(sdk.registration.inputs[2].name), std::string("abackward"));
  for (const auto& input : sdk.registration.inputs) CHECK_EQ(input.value_type, SCS_VALUE_TYPE_float);

  const auto emit_float = [&](std::uint32_t flags, std::uint32_t index, float expected) {
    scs_input_event_t event{};
    CHECK_EQ(sdk.registration.device.input_event_callback(&event, flags,
        sdk.registration.device.callback_context), SCS_RESULT_ok);
    CHECK_EQ(event.input_index, index);
    CHECK_NEAR(event.value_float.value, expected, 0.0001);
  };

  emit_float(SCS_INPUT_EVENT_CALLBACK_FLAG_first_in_frame, 0, 0.0f);
  emit_float(0, 1, 0.0f);
  emit_float(0, 2, 0.0f);
  scs_input_event_t exhausted{};
  CHECK_EQ(sdk.registration.device.input_event_callback(&exhausted, 0,
      sdk.registration.device.callback_context), SCS_RESULT_not_found);

  CHECK(plugin.SetCommand({0.5f, 0.4f, 0.2f, true, now_ns}));
  emit_float(SCS_INPUT_EVENT_CALLBACK_FLAG_first_in_frame, 0, 0.5f);
  emit_float(0, 1, 0.0f);
  emit_float(0, 2, 0.2f);

  now_ns += 100'000'000ULL;
  emit_float(SCS_INPUT_EVENT_CALLBACK_FLAG_first_in_frame, 0, 0.5f);
  emit_float(0, 1, 0.0f);
  emit_float(0, 2, 0.2f);
  now_ns += 1ULL;
  emit_float(SCS_INPUT_EVENT_CALLBACK_FLAG_first_in_frame, 0, 0.0f);
  emit_float(0, 1, 0.0f);
  emit_float(0, 2, 0.0f);
  plugin.Shutdown();
}

ETS2AP_TEST(InputPluginRejectsUnsafeCommandAndStaysNeutral) {
  FakeInputSdk sdk;
  InputPlugin plugin;
  std::uint64_t now_ns = 5'000'000'000ULL;
  InputPluginOptions options{};
  options.now_ns = [&] { return std::optional<std::uint64_t>{now_ns}; };
  CHECK_EQ(plugin.Init(SCS_INPUT_VERSION_1_00, sdk.params(), options), SCS_RESULT_ok);

  CHECK(!plugin.SetCommand({0.1f, 1.1f, 0.0f, true, now_ns}));
  scs_input_event_t event{};
  CHECK_EQ(sdk.registration.device.input_event_callback(&event,
      SCS_INPUT_EVENT_CALLBACK_FLAG_first_in_frame, sdk.registration.device.callback_context),
      SCS_RESULT_ok);
  CHECK_EQ(event.input_index, 0u);
  CHECK_NEAR(event.value_float.value, 0.0, 0.0001);

  CHECK(!plugin.SetCommand({0.1f, 0.0f, 0.0f, true, now_ns + 1}));
  CHECK(!plugin.SetCommand({0.1f, 0.0f, 0.0f, true, now_ns - 100'000'001ULL}));
  CHECK(!plugin.SetCommand({0.1f, 0.0f, 0.0f, false, now_ns}));
  CHECK(plugin.SetCommand({0.0f, 0.0f, 0.0f, false, now_ns}));
  CHECK_EQ(sdk.registration.device.input_event_callback(&event, 0,
      sdk.registration.device.callback_context), SCS_RESULT_ok);
  CHECK_NEAR(event.value_float.value, 0.0, 0.0001);
  CHECK_EQ(sdk.registration.device.input_event_callback(&event, 0,
      sdk.registration.device.callback_context), SCS_RESULT_ok);
  CHECK_NEAR(event.value_float.value, 0.0, 0.0001);
  ++now_ns;
  CHECK(plugin.SetCommand({0.25f, 0.0f, 0.0f, true, now_ns}));
  CHECK(!plugin.SetCommand({0.5f, 0.0f, 0.0f, true, now_ns}));
  CHECK(!plugin.SetCommand({0.5f, 0.0f, 0.0f, true, now_ns - 1}));
  CHECK_EQ(sdk.registration.device.input_event_callback(&event,
      SCS_INPUT_EVENT_CALLBACK_FLAG_first_in_frame, sdk.registration.device.callback_context),
      SCS_RESULT_ok);
  CHECK_NEAR(event.value_float.value, 0.0, 0.0001);
  plugin.Shutdown();
}

ETS2AP_TEST(InputExportsStartAndStopTheControlHost) {
  FakeInputSdk sdk;
  CHECK(!ets2ap::plugin::GlobalControlHost().IsRunning());
  CHECK_EQ(scs_input_init(SCS_INPUT_VERSION_1_00, sdk.params()), SCS_RESULT_ok);
  CHECK(ets2ap::plugin::GlobalControlHost().IsRunning());
  scs_input_shutdown();
  CHECK(!ets2ap::plugin::GlobalControlHost().IsRunning());
}
}  // namespace

ETS2AP_TEST_MAIN()
