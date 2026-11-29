// Edited by: OpenAI-Codex_service_app
// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_desktop_review
using System;
using System.Buffers.Binary;
using ETS2AP.Ui;

internal static class PhysicalInputV2Checks
{
    internal static void Run()
    {
        CheckGoldenFrame();
        CheckCrossLanguageGoldenFrame();
        CheckFlags();
        CheckAuthorizationFlags();
        CheckZeroValues();
        CheckObservedTimestamp();
    }

    internal static void CheckGoldenFrame()
    {
        byte[] expected =
        {
            0x45, 0x32, 0x50, 0x49, 0x02, 0x00, 0x01, 0x00,
            0x20, 0x00, 0x00, 0x00, 0x08, 0x07, 0x06, 0x05,
            0x04, 0x03, 0x02, 0x01, 0x18, 0x17, 0x16, 0x15,
            0x14, 0x13, 0x12, 0x11, 0x00, 0x00, 0x00, 0x00
        };
        byte[] actual = PhysicalInputPipeProtocolV2.CreateFrame(
            0x0102030405060708UL, true, false, 0x1112131415161718UL);

        Require(actual.Length == expected.Length, "Frame length must be 32 bytes.");
        for (int index = 0; index < expected.Length; index++)
        {
            Require(actual[index] == expected[index], $"Unexpected frame byte at offset {index}.");
        }
    }

    internal static void CheckCrossLanguageGoldenFrame()
    {
        byte[] expected =
        {
            0x45, 0x32, 0x50, 0x49, 0x02, 0x00, 0x03, 0x00,
            0x20, 0x00, 0x00, 0x00, 0x08, 0x07, 0x06, 0x05,
            0x04, 0x03, 0x02, 0x01, 0x88, 0x77, 0x66, 0x55,
            0x44, 0x33, 0x22, 0x11, 0x00, 0x00, 0x00, 0x00
        };
        byte[] actual = PhysicalInputPipeProtocolV2.CreateFrame(
            0x0102030405060708UL, true, true, 0x1122334455667788UL);

        Require(actual.Length == expected.Length, "Cross-language frame length must be 32 bytes.");
        for (int index = 0; index < expected.Length; index++)
        {
            Require(actual[index] == expected[index],
                $"Unexpected cross-language frame byte at offset {index}.");
        }
    }

    internal static void CheckFlags()
    {
        CheckFlagsForInput(true, false, 0x0001);
        CheckFlagsForInput(true, true, 0x0003);
        CheckFlagsForInput(false, false, 0x0002);
        CheckFlagsForInput(false, true, 0x0002);
    }

    internal static void CheckZeroValues()
    {
        ExpectOutOfRange(
            () => PhysicalInputPipeProtocolV2.CreateFrame(0, true, false, 1),
            "sequence");
        ExpectOutOfRange(
            () => PhysicalInputPipeProtocolV2.CreateFrame(1, true, false, 0),
            "sourceObservedTimestampNs");
    }

    internal static void CheckAuthorizationFlags()
    {
        byte[] authorized = PhysicalInputPipeProtocolV2.CreateFrame(2, true, false, 42, true);
        Require(BinaryPrimitives.ReadUInt16LittleEndian(authorized.AsSpan(6)) == 0x0005,
            "An authorized report must retain the independent input-available flag.");
        foreach ((ulong sequence, bool available, bool manual) in new[]
        {
            (1UL, true, false), (2UL, false, false), (2UL, true, true)
        })
        {
            bool rejected = false;
            try { _ = PhysicalInputPipeProtocolV2.CreateFrame(sequence, available, manual, 42, true); }
            catch (ArgumentException) { rejected = true; }
            Require(rejected, "An authorized first, unavailable, or manual report must be rejected.");
        }
    }

    internal static void CheckObservedTimestamp()
    {
        const ulong observed = 0x020406080A0C0E10UL;
        byte[] first = PhysicalInputPipeProtocolV2.CreateFrame(1, true, false, observed);
        byte[] second = PhysicalInputPipeProtocolV2.CreateFrame(2, false, false, observed);
        byte[] maximum = PhysicalInputPipeProtocolV2.CreateFrame(
            ulong.MaxValue, true, true, ulong.MaxValue);

        Require(BinaryPrimitives.ReadUInt64LittleEndian(first.AsSpan(20)) == observed,
            "The supplied observation timestamp must be retained.");
        Require(BinaryPrimitives.ReadUInt64LittleEndian(second.AsSpan(20)) == observed,
            "A later frame must not refresh the supplied observation timestamp.");
        Require(BinaryPrimitives.ReadUInt64LittleEndian(maximum.AsSpan(12)) == ulong.MaxValue,
            "The maximum nonzero sequence must be retained.");
        Require(BinaryPrimitives.ReadUInt64LittleEndian(maximum.AsSpan(20)) == ulong.MaxValue,
            "The maximum nonzero observation timestamp must be retained.");
    }

    private static void CheckFlagsForInput(bool available, bool manual, ushort expected)
    {
        byte[] frame = PhysicalInputPipeProtocolV2.CreateFrame(1, available, manual, 1);
        ushort actual = BinaryPrimitives.ReadUInt16LittleEndian(frame.AsSpan(6));
        Require(actual == expected, "The flags must reflect the input and fail closed when unavailable.");
    }

    private static void ExpectOutOfRange(Action action, string parameterName)
    {
        try
        {
            action();
        }
        catch (ArgumentOutOfRangeException exception) when (exception.ParamName == parameterName)
        {
            return;
        }

        throw new InvalidOperationException($"Zero {parameterName} must be rejected.");
    }

    private static void Require(bool condition, string message)
    {
        if (!condition)
        {
            throw new InvalidOperationException(message);
        }
    }
}
