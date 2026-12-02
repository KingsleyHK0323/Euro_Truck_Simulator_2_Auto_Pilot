// Edited by: OpenAI-Codex (OpenAI-Codex_Responsible: Source_Code)
#include "ets2ap/plugin/physical_input_monitor.h"

#include <Windows.h>
#include <Xinput.h>

#include <algorithm>
#include <cstdlib>
#include <limits>
#include <vector>

namespace ets2ap::plugin {
namespace {

std::uint16_t ReadU16(const std::byte* data) noexcept {
    return static_cast<std::uint16_t>(std::to_integer<std::uint8_t>(data[0])) |
        static_cast<std::uint16_t>(std::to_integer<std::uint8_t>(data[1]) << 8);
}

std::uint32_t ReadU32(const std::byte* data) noexcept {
    return static_cast<std::uint32_t>(std::to_integer<std::uint8_t>(data[0])) |
        (static_cast<std::uint32_t>(std::to_integer<std::uint8_t>(data[1])) << 8) |
        (static_cast<std::uint32_t>(std::to_integer<std::uint8_t>(data[2])) << 16) |
        (static_cast<std::uint32_t>(std::to_integer<std::uint8_t>(data[3])) << 24);
}

std::uint64_t ReadU64(const std::byte* data) noexcept {
    std::uint64_t value = 0;
    for (std::size_t index = 0; index < sizeof(value); ++index)
        value |= static_cast<std::uint64_t>(std::to_integer<std::uint8_t>(data[index])) <<
                 (index * 8);
    return value;
}

using XInputGetStateFunction = DWORD(WINAPI*)(DWORD, XINPUT_STATE*);

struct XInputApi {
    HMODULE module{};
    XInputGetStateFunction get_state{};
};

XInputApi LoadSystemXInput() noexcept {
    HMODULE module = LoadLibraryExW(L"xinput1_4.dll", nullptr,
                                    LOAD_LIBRARY_SEARCH_SYSTEM32);
    if (!module) {
        module = LoadLibraryExW(L"xinput9_1_0.dll", nullptr,
                                LOAD_LIBRARY_SEARCH_SYSTEM32);
    }
    if (!module) return {};

    const auto get_state = reinterpret_cast<XInputGetStateFunction>(
        GetProcAddress(module, "XInputGetState"));
    if (!get_state) {
        FreeLibrary(module);
        return {};
    }
    return {module, get_state};
}

const XInputApi& SystemXInput() noexcept {
    static const XInputApi api = LoadSystemXInput();
    return api;
}

bool IsXInputActive(const XINPUT_GAMEPAD& gamepad) noexcept {
    return gamepad.wButtons != 0 ||
        gamepad.bLeftTrigger > XINPUT_GAMEPAD_TRIGGER_THRESHOLD ||
        gamepad.bRightTrigger > XINPUT_GAMEPAD_TRIGGER_THRESHOLD ||
        std::abs(static_cast<int>(gamepad.sThumbLX)) > XINPUT_GAMEPAD_LEFT_THUMB_DEADZONE ||
        std::abs(static_cast<int>(gamepad.sThumbLY)) > XINPUT_GAMEPAD_LEFT_THUMB_DEADZONE ||
        std::abs(static_cast<int>(gamepad.sThumbRX)) > XINPUT_GAMEPAD_RIGHT_THUMB_DEADZONE ||
        std::abs(static_cast<int>(gamepad.sThumbRY)) > XINPUT_GAMEPAD_RIGHT_THUMB_DEADZONE;
}

std::uint16_t ReadAsyncKeyState(int key) noexcept {
    return static_cast<std::uint16_t>(GetAsyncKeyState(key));
}

bool ReadDeviceInventory(PhysicalInputTopology& topology) noexcept {
    UINT count = 0;
    constexpr UINT kFailure = std::numeric_limits<UINT>::max();
    if (GetRawInputDeviceList(nullptr, &count, sizeof(RAWINPUTDEVICELIST)) == kFailure ||
        count > 4096) return false;

    try {
        std::vector<RAWINPUTDEVICELIST> devices(count);
        if (count != 0) {
            UINT actual_count = count;
            const auto written = GetRawInputDeviceList(devices.data(), &actual_count,
                                                      sizeof(RAWINPUTDEVICELIST));
            if (written == kFailure || written > count) return false;
            devices.resize(written);
        }
        for (const auto& device : devices) {
            switch (device.dwType) {
            case RIM_TYPEKEYBOARD: ++topology.keyboards; break;
            case RIM_TYPEMOUSE: ++topology.mice; break;
            case RIM_TYPEHID: ++topology.hid_devices; break;
            default: return false;
            }
        }
        return true;
    } catch (...) {
        return false;
    }
}

} // namespace

bool DecodeKeyboardInputFrame(std::span<const std::byte> frame,
                              std::uint64_t previous_sequence,
                              KeyboardInputReport& report) noexcept {
    const bool timestamped = frame.size() == kTimestampedInputFrameSize;
    if ((!timestamped && frame.size() != kKeyboardInputFrameSize) ||
        frame[0] != std::byte{'E'} || frame[1] != std::byte{'2'} ||
        frame[2] != std::byte{'P'} || frame[3] != std::byte{'I'} ||
        ReadU16(frame.data() + 4) != (timestamped ? 2 : 1) ||
        ReadU32(frame.data() + 8) != frame.size() ||
        ReadU32(frame.data() + (timestamped ? 28 : 20)) != 0) return false;

    const std::uint16_t flags = ReadU16(frame.data() + 6);
    if ((flags & ~(timestamped ? 0x0007U : 0x0003U)) != 0) return false;
    const bool available = (flags & 0x0001U) != 0;
    const bool manual_input_active = (flags & 0x0002U) != 0;
    const bool authorized = (flags & 0x0004U) != 0;
    if (authorized && (!available || manual_input_active || previous_sequence == 0)) return false;
    if (!available && !manual_input_active) return false;

    const std::uint64_t sequence = ReadU64(frame.data() + 12);
    if (sequence == 0 || sequence <= previous_sequence) return false;
    const auto observed = timestamped ? ReadU64(frame.data() + 20) : 0;
    if (timestamped && observed == 0) return false;
    report = {sequence, available, manual_input_active, authorized, observed};
    return true;
}

void KeyboardInputReportState::BeginConnection(std::uint64_t authenticated_qpc_ns) noexcept {
    try {
        const std::lock_guard lock(mutex_);
        report_ = {};
        received_at_ = {};
        connected_ = true;
        authenticated_qpc_ns_ = authenticated_qpc_ns;
        last_received_qpc_ns_ = authenticated_qpc_ns;
        has_report_ = false;
    } catch (...) {
    }
}

bool KeyboardInputReportState::Update(
    const KeyboardInputReport& report,
    std::chrono::steady_clock::time_point received_at, std::uint64_t received_qpc_ns) noexcept {
    try {
        const std::lock_guard lock(mutex_);
        if (!connected_ || report.sequence == 0 ||
            (has_report_ && report.sequence <= report_.sequence) ||
            (!report.raw_input_available && !report.manual_input_active)) return false;
        // Edited by: OpenAI-Codex_native_readiness
        if (report.ui_authorized &&
            (!report.observed_qpc_ns || !report.raw_input_available || report.manual_input_active ||
             !has_report_ || received_at < received_at_ ||
             received_at - observed_at_ >= kKeyboardInputReportTimeout))
            return false;
        auto observed_at = received_at;
        if (has_report_ && (report.observed_qpc_ns == 0) != (report_.observed_qpc_ns == 0))
            return false;
        if (report.observed_qpc_ns) {
            if (authenticated_qpc_ns_ == 0 || received_qpc_ns < last_received_qpc_ns_ ||
                report.observed_qpc_ns <= authenticated_qpc_ns_ ||
                report.observed_qpc_ns > received_qpc_ns ||
                report.observed_qpc_ns < report_.observed_qpc_ns) return false;
            if (has_report_ && report.observed_qpc_ns == report_.observed_qpc_ns &&
                (report.ui_authorized != report_.ui_authorized ||
                 report.manual_input_active != report_.manual_input_active ||
                 report.raw_input_available != report_.raw_input_available)) return false;
            const auto age = received_qpc_ns - report.observed_qpc_ns;
            constexpr auto max_age_ns =
                std::chrono::duration_cast<std::chrono::nanoseconds>(kKeyboardInputReportTimeout).count();
            if (age >= static_cast<std::uint64_t>(max_age_ns)) return false;
            observed_at -= std::chrono::duration_cast<std::chrono::steady_clock::duration>(
                std::chrono::nanoseconds{static_cast<std::int64_t>(age)});
            if (has_report_ && report.observed_qpc_ns == report_.observed_qpc_ns)
                observed_at = std::min(observed_at, observed_at_);
            last_received_qpc_ns_ = received_qpc_ns;
        }
        observed_at_ = observed_at;
        report_ = report;
        received_at_ = received_at;
        has_report_ = true;
        return true;
    } catch (...) {
        return false;
    }
}

void KeyboardInputReportState::Disconnect() noexcept {
    try {
        const std::lock_guard lock(mutex_);
        report_ = {};
        received_at_ = {};
        connected_ = false;
        has_report_ = false;
    } catch (...) {
    }
}

KeyboardInputObservation KeyboardInputReportState::Snapshot(
    std::chrono::steady_clock::time_point now) const noexcept {
    try {
        const std::lock_guard lock(mutex_);
        if (!connected_ || !has_report_ || !report_.raw_input_available ||
            now < received_at_ || now - observed_at_ >= kKeyboardInputReportTimeout) {
            return {};
        }
        return {true, report_.manual_input_active, report_.ui_authorized};
    } catch (...) {
        return {};
    }
}

KeyboardInputReportState& GlobalKeyboardInputReportState() noexcept {
    static KeyboardInputReportState state;
    return state;
}

bool HasObservableKeyboardActivity(KeyboardStateReader read_key_state) noexcept {
    if (!read_key_state) return false;
    for (int key = 1; key <= 0xFE; ++key) {
        if ((read_key_state(key) & 0x8000U) != 0) return true;
    }
    return false;
}

PhysicalInputStatus EvaluatePhysicalInputSample(const PhysicalInputSample& sample) noexcept {
    const bool sample_valid = sample.keyboard_state_observed &&
        sample.xinput_probe_available && sample.device_inventory_available;
    return {
        sample_valid,
        sample_valid && sample.coverage_validated && !sample.unclassified_hid_present,
        !sample_valid || sample.keyboard_active || sample.xinput_active,
        sample.xinput_probe_available && sample.device_inventory_available
            ? std::optional{sample.topology} : std::nullopt};
}

PhysicalInputSample ReadSystemPhysicalInputSample(
    KeyboardInputObservation keyboard_input) noexcept {
    PhysicalInputSample sample{};
    sample.keyboard_state_observed = keyboard_input.available;
    sample.keyboard_active = keyboard_input.manual_input_active ||
        HasObservableKeyboardActivity(&ReadAsyncKeyState);

    const XInputApi& xinput = SystemXInput();
    sample.xinput_probe_available = xinput.get_state != nullptr;
    if (xinput.get_state) {
        for (DWORD index = 0; index < XUSER_MAX_COUNT; ++index) {
            XINPUT_STATE state{};
            const DWORD result = xinput.get_state(index, &state);
            if (result == ERROR_SUCCESS) {
                sample.topology.connected_xinput_slots |= 1U << index;
                sample.xinput_active = sample.xinput_active || IsXInputActive(state.Gamepad);
            } else if (result != ERROR_DEVICE_NOT_CONNECTED) {
                sample.xinput_probe_available = false;
            }
        }
    }

    sample.device_inventory_available = ReadDeviceInventory(sample.topology);
    sample.unclassified_hid_present = sample.topology.hid_devices != 0;
    // Device and keyboard/controller coverage still needs in-game validation.
    sample.coverage_validated = false;
    return sample;
}

} // namespace ets2ap::plugin
