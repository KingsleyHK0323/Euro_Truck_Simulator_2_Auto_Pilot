// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_capture_resolution
// Edited by: OpenAI-Codex
#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <span>

namespace ets2ap::plugin::signal_detail {

inline constexpr std::uint32_t kCanvasWidth = 1280;
inline constexpr std::uint32_t kCanvasHeight = 720;
inline constexpr std::uint32_t kMinSourceWidth = kCanvasWidth * 3 / 4;
inline constexpr std::uint32_t kMinSourceHeight = kCanvasHeight * 3 / 4;
inline constexpr std::uint32_t kLeft = 256;
inline constexpr std::uint32_t kTop = 32;
inline constexpr std::uint16_t kWidth = 768;
inline constexpr std::uint16_t kHeight = 320;
inline constexpr std::uint32_t kBytes = static_cast<std::uint32_t>(kWidth) * kHeight * 3;

struct Header {
    char magic[4];
    std::uint16_t major;
    std::uint16_t minor;
    std::uint64_t parent_sequence;
    std::uint64_t timestamp_ns;
    std::uint16_t width;
    std::uint16_t height;
    std::uint32_t payload_size;
};
static_assert(sizeof(Header) == 32 && offsetof(Header, parent_sequence) == 8 &&
              offsetof(Header, timestamp_ns) == 16 && offsetof(Header, payload_size) == 28);
inline constexpr std::size_t kExtent = sizeof(Header) + kBytes;

inline std::size_t SourcePixel(std::uint32_t sample, std::uint32_t canvas,
                               std::uint32_t source) noexcept {
    return static_cast<std::size_t>((2ULL * sample + 1) * source / (2ULL * canvas));
}

// Sample the same top-down mapped image as the small frame, including its actual row stride.
inline bool CopyCrop(std::span<const std::uint8_t> source, std::uint32_t width,
                     std::uint32_t height, std::uint32_t row_pitch, bool bgra,
                     std::span<std::uint8_t> rgb) noexcept {
    if (width < kMinSourceWidth || height < kMinSourceHeight || 4ULL * width > row_pitch ||
        source.size() < static_cast<std::uint64_t>(row_pitch) * height || rgb.size() != kBytes)
        return false;

    std::array<std::size_t, kWidth> columns;
    for (std::uint32_t x = 0; x < kWidth; ++x)
        columns[x] = 4 * SourcePixel(kLeft + x, kCanvasWidth, width);
    const auto red = bgra ? 2 : 0;
    const auto blue = bgra ? 0 : 2;
    auto* target = rgb.data();
    for (std::uint32_t y = 0; y < kHeight; ++y) {
        const auto* row = source.data() + SourcePixel(kTop + y, kCanvasHeight, height) * row_pitch;
        for (const auto offset : columns) {
            const auto* pixel = row + offset;
            *target++ = pixel[red];
            *target++ = pixel[1];
            *target++ = pixel[blue];
        }
    }
    return true;
}

// The caller holds the parent sequence odd until both the prefix and this tail are complete.
inline void WriteTail(std::span<std::byte> tail, std::span<const std::uint8_t> rgb,
                      std::uint64_t sequence, std::uint64_t timestamp_ns) noexcept {
    if (tail.size() < sizeof(Header)) return;
    Header header{};
    if (tail.size() >= kExtent && rgb.size() == kBytes && sequence != 0 &&
        (sequence & 1U) == 0 && timestamp_ns != 0) {
        header = {{'E', '2', 'S', 'D'}, 1, 0, sequence, timestamp_ns, kWidth, kHeight, kBytes};
        std::memcpy(tail.data() + sizeof(Header), rgb.data(), kBytes);
    }
    std::memcpy(tail.data(), &header, sizeof(header));
}

} // namespace ets2ap::plugin::signal_detail
