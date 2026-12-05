// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_capture_resolution
// Edited by: OpenAI-Codex
#include "../src/gameframe_signal_detail.h"
#include "ets2ap/test/test_framework.h"

#include <algorithm>
#include <array>
#include <vector>

namespace {
namespace detail = ets2ap::plugin::signal_detail;

void CheckCrop(std::uint32_t width, std::uint32_t height, std::size_t (*source_coordinate)(std::size_t)) {
    const auto pitch = 4 * width + 20;
    std::vector<std::uint8_t> source(static_cast<std::size_t>(pitch) * height, 0xFF);
    std::vector<std::uint8_t> crop(detail::kBytes);
    for (std::uint32_t y = 0; y < height; ++y) {
        for (std::uint32_t x = 0; x < width; ++x) {
            auto* p = source.data() + static_cast<std::size_t>(y) * pitch + x * 4;
            p[0] = static_cast<std::uint8_t>(x % 251);
            p[1] = static_cast<std::uint8_t>(y % 241);
            p[2] = static_cast<std::uint8_t>((x + y) % 233);
        }
    }
    for (bool bgra : {false, true}) {
        CHECK(detail::CopyCrop(source, width, height, pitch, bgra, crop));
        bool exact = true;
        for (std::size_t y = 0; y < 320 && exact; ++y) {
            for (std::size_t x = 0; x < 768; ++x) {
                const auto sx = source_coordinate(x + 256);
                const auto sy = source_coordinate(y + 32);
                const auto start = (y * 768 + x) * 3;
                if (crop[start] != (bgra ? (sx + sy) % 233 : sx % 251) ||
                    crop[start + 1] != sy % 241 ||
                    crop[start + 2] != (bgra ? sx % 251 : (sx + sy) % 233)) {
                    exact = false;
                    break;
                }
            }
        }
        CHECK(exact);
    }
    CHECK(!detail::CopyCrop(source, 640, 360, pitch, true, crop));
    CHECK(!detail::CopyCrop(source, 959, height, pitch, true, crop));
    CHECK(!detail::CopyCrop(source, width, 539, pitch, true, crop));
    CHECK(!detail::CopyCrop(source, width, height, 4 * width - 1, true, crop));
    CHECK(!detail::CopyCrop(std::span(source).first(source.size() - 1), width, height, pitch, true, crop));
}

ETS2AP_TEST(SignalCropReadsTheOriginalFrameAtPixelCentersAndRespectsStride) {
    CheckCrop(1920, 1080, [](std::size_t v) { return (6 * v + 3) / 4; });
}

ETS2AP_TEST(SignalCropAtMinimumResolutionRepeatsTheMiddleOfEachThreeSourcePixels) {
    CheckCrop(960, 540, [](std::size_t v) {
        constexpr std::array<std::size_t, 4> phase{0, 1, 1, 2};
        return 3 * (v / 4) + phase[v % 4];
    });
}

ETS2AP_TEST(SignalDetailHeaderIdentifiesItsParentAndClearsPreviouslyValidData) {
    std::vector<std::byte> tail(detail::kExtent, std::byte{0xD5});
    std::vector<std::uint8_t> rgb(detail::kBytes, 0x31);
    rgb.back() = 0xF2;
    detail::WriteTail(tail, rgb, 0x0102030405060708ULL, 0x1213141516171819ULL);
    constexpr std::array<std::uint8_t, 32> expected{
        'E', '2', 'S', 'D', 1, 0, 0, 0, 8, 7, 6, 5, 4, 3, 2, 1,
        0x19, 0x18, 0x17, 0x16, 0x15, 0x14, 0x13, 0x12,
        0, 3, 0x40, 1, 0, 0x40, 0x0B, 0};
    CHECK_EQ(std::memcmp(tail.data(), expected.data(), expected.size()), 0);
    CHECK_EQ(std::memcmp(tail.data() + expected.size(), rgb.data(), rgb.size()), 0);
    detail::WriteTail(tail, {}, 10, 20);
    CHECK(std::all_of(tail.begin(), tail.begin() + expected.size(), [](auto b) { return b == std::byte{}; }));
    detail::WriteTail(tail, rgb, 11, 30);
    CHECK(std::all_of(tail.begin(), tail.begin() + expected.size(), [](auto b) { return b == std::byte{}; }));
}
} // namespace
