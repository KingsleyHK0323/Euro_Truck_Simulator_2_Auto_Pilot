// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_Source_Code
#pragma once

#include <Windows.h>
#include <algorithm>
#include <chrono>

namespace ets2ap::plugin::detail {

using PipeClock = std::chrono::steady_clock;
enum class IoResult { Complete, Timeout, Failed };

// Poll the same event until it signals, the caller stops, or the frame expires.
template <typename Now, typename Stopped, typename Wait>
constexpr DWORD WaitForPipeEvent(PipeClock::time_point deadline, Now now, Stopped stopped,
                                 Wait wait) noexcept {
    using namespace std::chrono;
    while (!stopped()) {
        auto slice = milliseconds{25};
        if (deadline != PipeClock::time_point::max()) {
            const auto current = now();
            if (current >= deadline) break;
            slice = std::min(slice, ceil<milliseconds>(deadline - current));
        }
        const auto result = wait(static_cast<DWORD>(slice.count()));
        if (result != WAIT_TIMEOUT) return result;
    }
    return WAIT_TIMEOUT;
}

// Edited by: OpenAI-Codex_driver_authorization
constexpr IoResult AfterPipeCancellation(DWORD wait_result, DWORD completion_error,
                                         bool stopped, bool within_deadline) noexcept {
    if (wait_result != WAIT_TIMEOUT || stopped) return IoResult::Failed;
    if (completion_error == ERROR_SUCCESS && within_deadline) return IoResult::Complete;
    if (completion_error == ERROR_SUCCESS || completion_error == ERROR_OPERATION_ABORTED)
        return IoResult::Timeout;
    return IoResult::Failed;
}

constexpr IoResult FrameChunkResult(IoResult result, DWORD count, bool stopped,
                                    PipeClock::time_point observed,
                                    PipeClock::time_point deadline) noexcept {
    if (result != IoResult::Complete) return result;
    if (stopped || count == 0) return IoResult::Failed;
    return observed <= deadline ? IoResult::Complete : IoResult::Timeout;
}

} // namespace ets2ap::plugin::detail
