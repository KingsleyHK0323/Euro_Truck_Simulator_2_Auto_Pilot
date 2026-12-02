// Edited by: OpenAI-Codex_resume_native
// Edited by: OpenAI-Codex_Responsible: Source_Code
#include "ets2ap/plugin/input_plugin.h"
#include "ets2ap/test/test_framework.h"

#include <eurotrucks2/scssdk_eut2.h>

#include <cstdint>
#include <optional>

namespace {
class FrameTestSdk {
public:
    FrameTestSdk() {
        active_ = this;
        params_.common.game_name = "Test game";
        params_.common.game_id = SCS_GAME_ID_EUT2;
        params_.register_device = &RegisterDevice;
    }
    ~FrameTestSdk() { if (active_ == this) active_ = nullptr; }
    FrameTestSdk(const FrameTestSdk&) = delete;
    FrameTestSdk& operator=(const FrameTestSdk&) = delete;

    const scs_input_init_params_v100_t* Params() const noexcept { return &params_; }
    scs_input_device_t device{};
    bool activate_on_registration{true};

private:
    static SCSAPI_RESULT RegisterDevice(const scs_input_device_t* source) {
        if (!active_ || !source) return SCS_RESULT_generic_error;
        active_->device = *source;
        if (active_->activate_on_registration && source->input_active_callback)
            source->input_active_callback(1, source->callback_context);
        return SCS_RESULT_ok;
    }
    scs_input_init_params_v100_t params_{};
    static inline FrameTestSdk* active_{};
};

void ExpectEvent(FrameTestSdk& sdk, scs_u32_t flags, scs_u32_t expected_index,
                 float expected_value) {
    scs_input_event_t event{};
    const auto result = sdk.device.input_event_callback(&event, flags, sdk.device.callback_context);
    CHECK_EQ(result, SCS_RESULT_ok);
    if (result == SCS_RESULT_ok) {
        CHECK_EQ(event.input_index, expected_index);
        CHECK_NEAR(event.value_float.value, expected_value, 0.0001);
    }
}
} // namespace

// Exercises actual InputPlugin state across a complete neutralization between
// successive SDK events, followed by a newer command in the same SDK frame.
ETS2AP_TEST(InputPluginDoesNotReuseFrameCachedBeforeNeutralization) {
    for (int mode = 0; mode < 3; ++mode) {
        FrameTestSdk sdk;
        ets2ap::plugin::InputPlugin plugin;
        std::uint64_t now_ns = 1'000'000'000ULL;
        ets2ap::plugin::InputPluginOptions options{};
        options.now_ns = [&now_ns] { return std::optional<std::uint64_t>{now_ns}; };
        const auto initialized = plugin.Init(SCS_INPUT_VERSION_1_00, sdk.Params(), options);
        CHECK_EQ(initialized, SCS_RESULT_ok);
        if (initialized != SCS_RESULT_ok || !sdk.device.input_event_callback) return;

        CHECK(plugin.SetCommand({0.25f, 0.65f, 0.0f, true, now_ns}));
        ExpectEvent(sdk, SCS_INPUT_EVENT_CALLBACK_FLAG_first_in_frame, 0, 0.25f);
        ++now_ns;
        if (mode == 0) {
            plugin.Neutralize();
        } else if (mode == 1) {
            CHECK(plugin.SetCommand({0.0f, 0.0f, 0.0f, false, now_ns}));
        } else {
            CHECK(!plugin.SetCommand({0.0f, 2.0f, 0.0f, true, now_ns}));
        }
        ++now_ns;
        CHECK(plugin.SetCommand({0.75f, 0.85f, 0.0f, true, now_ns}));
        ExpectEvent(sdk, 0, 1, 0.0f);
        ExpectEvent(sdk, 0, 2, 0.0f);
        ExpectEvent(sdk, SCS_INPUT_EVENT_CALLBACK_FLAG_first_in_frame, 0, 0.75f);
        ExpectEvent(sdk, 0, 1, 0.85f);
        plugin.Shutdown();
    }
}

// Each SDK event must use the original cached command time, even if a newer
// command is published before the remaining events of that same frame.
ETS2AP_TEST(InputPluginRechecksCachedFrameTimeBeforeEveryEvent) {
    for (int mode = 0; mode < 5; ++mode) {
        FrameTestSdk sdk;
        ets2ap::plugin::InputPlugin plugin;
        std::optional<std::uint64_t> now_ns{1'000'000'000ULL};
        ets2ap::plugin::InputPluginOptions options{};
        options.now_ns = [&now_ns] { return now_ns; };
        const auto initialized = plugin.Init(SCS_INPUT_VERSION_1_00, sdk.Params(), options);
        CHECK_EQ(initialized, SCS_RESULT_ok);
        if (initialized != SCS_RESULT_ok || !sdk.device.input_event_callback) return;

        CHECK(plugin.SetCommand({0.25f, 0.65f, 0.0f, true, *now_ns}));
        if (mode == 2) *now_ns += 5'000'000ULL;
        ExpectEvent(sdk, SCS_INPUT_EVENT_CALLBACK_FLAG_first_in_frame, 0, 0.25f);
        if (mode == 0) {
            *now_ns += 100'000'001ULL;
        } else if (mode == 1) {
            *now_ns += 100'000'000ULL;
            ExpectEvent(sdk, 0, 1, 0.65f);
            ++*now_ns;
            ExpectEvent(sdk, 0, 2, 0.0f);
            plugin.Shutdown();
            continue;
        } else if (mode == 2) {
            *now_ns -= 1'000'000ULL;
        } else if (mode == 3) {
            now_ns.reset();
        } else {
            *now_ns += 100'000'001ULL;
            CHECK(plugin.SetCommand({0.75f, 0.85f, 0.0f, true, *now_ns}));
        }
        ExpectEvent(sdk, 0, 1, 0.0f);
        ExpectEvent(sdk, 0, 2, 0.0f);
        plugin.Shutdown();
    }
}

// Edited by: OpenAI-Codex_native_readiness
ETS2AP_TEST(InputPluginRetainsFreshFrameAcrossOrdinaryCommandUpdate) {
    FrameTestSdk sdk;
    ets2ap::plugin::InputPlugin plugin;
    std::uint64_t now_ns = 1'000'000'000ULL;
    ets2ap::plugin::InputPluginOptions options{};
    options.now_ns = [&] { return std::optional{now_ns}; };
    const auto initialized = plugin.Init(SCS_INPUT_VERSION_1_00, sdk.Params(), options);
    CHECK_EQ(initialized, SCS_RESULT_ok);
    if (initialized != SCS_RESULT_ok || !sdk.device.input_event_callback) return;
    CHECK(plugin.SetCommand({0.25f, 0.7f, 0.0f, true, now_ns}));
    ExpectEvent(sdk, SCS_INPUT_EVENT_CALLBACK_FLAG_first_in_frame, 0, 0.25f);
    ++now_ns;
    CHECK(plugin.SetCommand({0.5f, 0.1f, 0.0f, true, now_ns}));
    ExpectEvent(sdk, 0, 1, 0.7f);
    ExpectEvent(sdk, 0, 2, 0.0f);
    ExpectEvent(sdk, SCS_INPUT_EVENT_CALLBACK_FLAG_first_in_frame, 0, 0.5f);
    ExpectEvent(sdk, 0, 1, 0.1f);
    plugin.Shutdown();
}

// The mock SDK permits registration again; actual game-side reinitialization is unverified.
ETS2AP_TEST(InputPluginAllowsNormalSameObjectRestartWithMockSdk) {
    FrameTestSdk sdk;
    ets2ap::plugin::InputPlugin plugin;
    std::uint64_t now_ns = 2'000'000'000ULL;
    ets2ap::plugin::InputPluginOptions options{};
    options.now_ns = [&now_ns] { return std::optional<std::uint64_t>{now_ns}; };
    const auto first = plugin.Init(SCS_INPUT_VERSION_1_00, sdk.Params(), options);
    CHECK_EQ(first, SCS_RESULT_ok);
    if (first != SCS_RESULT_ok || !sdk.device.input_event_callback) return;
    CHECK(plugin.SetCommand({0.25f, 0.0f, 0.0f, true, now_ns}));
    plugin.Shutdown();

    ++now_ns;
    const auto second = plugin.Init(SCS_INPUT_VERSION_1_00, sdk.Params(), options);
    CHECK_EQ(second, SCS_RESULT_ok);
    if (second != SCS_RESULT_ok || !sdk.device.input_event_callback) return;
    ExpectEvent(sdk, SCS_INPUT_EVENT_CALLBACK_FLAG_first_in_frame, 0, 0.0f);
    CHECK(plugin.SetCommand({0.75f, 0.0f, 0.0f, true, now_ns}));
    ExpectEvent(sdk, SCS_INPUT_EVENT_CALLBACK_FLAG_first_in_frame, 0, 0.75f);
    plugin.Shutdown();
}

ETS2AP_TEST(InputPluginExpiresNonzeroBrakeAfterExactDeadline) {
    FrameTestSdk sdk;
    ets2ap::plugin::InputPlugin plugin;
    std::uint64_t now_ns = 3'000'000'000ULL;
    ets2ap::plugin::InputPluginOptions options{};
    options.now_ns = [&now_ns] { return std::optional<std::uint64_t>{now_ns}; };
    const auto initialized = plugin.Init(SCS_INPUT_VERSION_1_00, sdk.Params(), options);
    CHECK_EQ(initialized, SCS_RESULT_ok);
    if (initialized != SCS_RESULT_ok || !sdk.device.input_event_callback) return;
    CHECK(plugin.SetCommand({0.25f, 0.0f, 0.35f, true, now_ns}));
    ExpectEvent(sdk, SCS_INPUT_EVENT_CALLBACK_FLAG_first_in_frame, 0, 0.25f);
    now_ns += 100'000'000ULL;
    ExpectEvent(sdk, 0, 1, 0.0f);
    ++now_ns;
    ExpectEvent(sdk, 0, 2, 0.0f);
    plugin.Shutdown();
}

ETS2AP_TEST(InputPluginFastSdkReactivationRequiresNewCommandFromNewActivity) {
    FrameTestSdk sdk;
    ets2ap::plugin::InputPlugin plugin;
    std::uint64_t now_ns = 1'000'000'000ULL;
    ets2ap::plugin::InputPluginOptions options{};
    options.now_ns = [&] { return std::optional{now_ns}; };
    CHECK_EQ(plugin.Init(SCS_INPUT_VERSION_1_00, sdk.Params(), options), SCS_RESULT_ok);
    const auto activity = sdk.device.input_active_callback;
    CHECK(activity != nullptr);
    if (!activity || !sdk.device.input_event_callback) return;
    const auto initial = plugin.DeviceActivity();
    CHECK(plugin.SetCommand({0.25f, 0.7f, 0, true, now_ns}, initial));
    ExpectEvent(sdk, SCS_INPUT_EVENT_CALLBACK_FLAG_first_in_frame, 0, 0.25f);
    activity(0, sdk.device.callback_context);
    ++now_ns;
    CHECK(!plugin.SetCommand({0.3f, 0, 0, true, now_ns}));
    CHECK(plugin.SetCommand({0, 0, 0, false, now_ns}));
    activity(1, sdk.device.callback_context);
    const auto current = plugin.DeviceActivity();
    CHECK_NE(initial, current);
    ++now_ns;
    CHECK(!plugin.SetCommand({0.4f, 0.5f, 0, true, now_ns}, initial));
    ExpectEvent(sdk, 0, 1, 0.0f);
    ExpectEvent(sdk, SCS_INPUT_EVENT_CALLBACK_FLAG_first_in_frame, 0, 0.0f);
    CHECK(plugin.SetCommand({0.4f, 0.5f, 0, true, now_ns}, current));
    ExpectEvent(sdk, SCS_INPUT_EVENT_CALLBACK_FLAG_first_in_frame, 0, 0.4f);
    activity(0, sdk.device.callback_context);
    activity(1, sdk.device.callback_context);
    ExpectEvent(sdk, 0, 1, 0.0f);
    ExpectEvent(sdk, SCS_INPUT_EVENT_CALLBACK_FLAG_first_in_frame, 0, 0.0f);
    plugin.Shutdown();
}

ETS2AP_TEST(InputPluginWaitsForExplicitSdkActivationOnEveryRegistration) {
    FrameTestSdk sdk;
    sdk.activate_on_registration = false;
    ets2ap::plugin::InputPlugin plugin;
    std::uint64_t now = 1'000'000'000ULL;
    ets2ap::plugin::InputPluginOptions options{};
    options.now_ns = [&] { return std::optional{now}; };
    for (int registration = 0; registration < 2; ++registration) {
        CHECK_EQ(plugin.Init(SCS_INPUT_VERSION_1_00, sdk.Params(), options), SCS_RESULT_ok);
        const auto inactive = plugin.DeviceActivity();
        CHECK_EQ(inactive & 1ULL, 0ULL);
        CHECK(plugin.SetCommand({0, 0, 0, false, ++now}));
        CHECK(!plugin.SetCommand({0.2f, 0.5f, 0, true, ++now}, inactive));
        ExpectEvent(sdk, SCS_INPUT_EVENT_CALLBACK_FLAG_first_in_frame, 0, 0.0f);
        CHECK_EQ(plugin.DeviceActivity(), inactive);
        sdk.device.input_active_callback(1, sdk.device.callback_context);
        CHECK(!plugin.SetCommand({0.2f, 0.5f, 0, true, ++now}, inactive));
        ExpectEvent(sdk, SCS_INPUT_EVENT_CALLBACK_FLAG_first_in_frame, 0, 0.0f);
        CHECK(plugin.SetCommand({0.2f, 0.5f, 0, true, ++now}));
        ExpectEvent(sdk, SCS_INPUT_EVENT_CALLBACK_FLAG_first_in_frame, 0, 0.2f);
        plugin.Shutdown();
        CHECK_EQ(plugin.DeviceActivity() & 1ULL, 0ULL);
    }
}
