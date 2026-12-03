// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_desktop_review
// Edited by: OpenAI-Codex_Source_Code
// Edited by: OpenAI-Codex
using ETS2AP.Ui;

internal static class GameControlSetupPromptChecks
{
    internal static void Run()
    {
        const long firstGame = 123;
        const long nextGame = 456;
        var session = new GameControlMovementSession(1, 2, 345, firstGame);
        var prompt = new GameControlSetupPrompt();
        Require(!prompt.IsVisible(true), "A game must be identified before showing the prompt.");
        prompt.ObserveGame(firstGame);
        Require(prompt.Advance(12_500, null, null) == GameControlSetupTransition.None &&
            prompt.Phase == GameControlSetupPhase.Ready && prompt.IsVisible(true),
            "The first action must remain available after twelve seconds.");
        Require(!prompt.IsVisible(false), "Another foreground application must hide the prompt.");

        Require(prompt.TryStart(firstGame, 13_000, 13_000), "The player must be able to start the check.");
        Require(!prompt.TryStart(firstGame, 13_001, 13_001), "A pending check must not restart itself.");
        Require(prompt.Advance(18_999, null, null) == GameControlSetupTransition.None &&
            prompt.Phase == GameControlSetupPhase.Checking, "The check must retain its full timeout.");
        Require(prompt.Advance(19_000, null, null) == GameControlSetupTransition.TimedOut &&
            prompt.Phase == GameControlSetupPhase.Failed && prompt.IsVisible(true),
            "A timeout must display a clickable failure message.");
        Require(prompt.TryStart(firstGame, 19_001, 19_001), "The player can retry immediately after a timeout.");
        Require(prompt.Advance(25_001, null, null) == GameControlSetupTransition.TimedOut,
            "A retry must have its own timeout.");
        Require(prompt.Advance(29_500, null, null) == GameControlSetupTransition.None &&
            prompt.Phase == GameControlSetupPhase.Failed, "The timeout message should remain briefly visible.");
        Require(prompt.Advance(29_501, null, null) == GameControlSetupTransition.None &&
            prompt.Phase == GameControlSetupPhase.Ready && prompt.IsVisible(true),
            "After the message, the prompt must return to a retryable action.");

        Require(prompt.TryStart(firstGame, 29_502, 29_502, 42), "The restored action must start another check.");
        Require(prompt.Advance(29_503, session, null) == GameControlSetupTransition.Connected &&
            prompt.Phase == GameControlSetupPhase.Succeeded && prompt.IsVisible(true),
            "A successful check should display confirmation.");
        Require(prompt.Advance(65_000, session, null) == GameControlSetupTransition.None && prompt.IsVisible(true),
            "Confirmation must remain visible until the player finishes.");
        Require(!prompt.ObserveForegroundChange(99, 29_501, 65_000) &&
            !prompt.ObserveForegroundChange(42, 65_000, 65_000),
            "Earlier focus notifications and the checked window itself must preserve registration.");
        Require(prompt.TryDismiss(GameControlSetupDismissal.Skip, () => false) && !prompt.IsVisible(true), "Skipping without axes must close the verification prompt.");
        Require(!prompt.TryDismiss(GameControlSetupDismissal.Skip, () => false), "A closed prompt must not finish again.");
        Require(prompt.TryStart(firstGame, 65_001, 65_001), "The shortcut can start a new check after hiding.");
        Require(prompt.Advance(65_002, session, null) == GameControlSetupTransition.Connected && prompt.IsVisible(true),
            "A reopened check can show confirmation again without another click.");
        Require(prompt.Advance(65_003, null, null) == GameControlSetupTransition.None &&
            prompt.Phase == GameControlSetupPhase.Ready && !prompt.TryDismiss(GameControlSetupDismissal.Skip, () => false),
            "A control disconnect must replace Done with a retryable action.");
        Require(prompt.TryStart(firstGame, 65_004, 800), "The same action must retry.");
        Require(prompt.Advance(65_005, session, 800) == GameControlSetupTransition.None &&
            prompt.Advance(65_006, session, null) == GameControlSetupTransition.None &&
            prompt.Advance(65_007, session, 801) == GameControlSetupTransition.Connected,
            "Retry requires a complete projected reading newer than the click.");
        var status = new UiStatus("ready", null, 1, null, null, null, null, null,
            new NativeControlStatus("connected", "disengaged", null), 802, null, null)
        {
            MessageVersion = "1.3", NegotiatedVersion = "1.3",
            EventIdentity = new UiStatusEventIdentity(session.Epoch, session.Generation, 4)
        };
        prompt.ObserveStatus(status, () => 802);
        Require(prompt.Advance(65_008, session, null) == GameControlSetupTransition.None &&
            prompt.Phase == GameControlSetupPhase.Succeeded, "A missing axis sample alone cannot revoke registration.");
        var focusPrompt = new GameControlSetupPrompt();
        focusPrompt.ObserveGame(firstGame);
        Require(focusPrompt.TryStart(firstGame, 1, 1, 42) &&
            focusPrompt.Advance(2, session, 802) == GameControlSetupTransition.Connected, "Focus check registration failed.");
        focusPrompt.ObserveStatus(status, () => 802);
        Require(focusPrompt.Phase == GameControlSetupPhase.Succeeded, "Absent perception cannot establish focus loss.");
        var unfocused = new PerceptionStatus(false, null, false, false, false, null, null);
        focusPrompt.ObserveStatus(status with { Perception = unfocused }, () => 803);
        Require(focusPrompt.Phase == GameControlSetupPhase.Succeeded,
            "An unavailable frame reports false focus and must preserve registration.");
        Require(focusPrompt.ObserveForegroundChange(99, 3, 3), "A switch away from the checked window was missed.");
        focusPrompt.ObserveStatus(status, () => 804);
        Require(focusPrompt.Phase == GameControlSetupPhase.Ready &&
            !focusPrompt.TryDismiss(GameControlSetupDismissal.Done, () => true),
            "A reported focus loss followed by recovery cannot restore a previous Done action.");
        prompt.ObserveStatus(status with { Control = new NativeControlStatus("disconnected", null, null) }, () => 803);
        prompt.ObserveStatus(status, () => 804);
        Require(prompt.Phase == GameControlSetupPhase.Ready && !prompt.TryDismiss(GameControlSetupDismissal.Skip, () => false),
            "A disconnect followed by a connected status between timer ticks still requires retry.");
        Require(prompt.TryStart(firstGame, 65_009, 810) &&
            prompt.Advance(65_010, session, 811) == GameControlSetupTransition.Connected, "Fresh retry failed.");
        var replacement = session with { Generation = session.Generation + 1 };
        Require(prompt.Advance(65_011, replacement, 812) == GameControlSetupTransition.None &&
            prompt.Phase == GameControlSetupPhase.Ready, "Even an already-connected replacement must re-register.");
        Require(prompt.TryStart(firstGame, 65_012, 820, 42), "New service retry failed to start.");
        prompt.ObserveStatus(null, () => 825);
        Require(prompt.Advance(65_013, replacement, 821) == GameControlSetupTransition.None &&
            prompt.Advance(65_014, replacement, 826) == GameControlSetupTransition.Connected,
            "A service restart during retry must exclude buffered samples even if they postdate the click.");
        Require(prompt.ObserveForegroundChange(99, 65_013, 65_014) &&
            !prompt.ObserveForegroundChange(42, 65_014, 65_014),
            "A reported focus loss and return between ticks must revoke the previous attempt.");
        Require(!prompt.TryDismiss(GameControlSetupDismissal.Skip, () => false) && prompt.TryStart(firstGame, 65_014, 830) &&
            prompt.Advance(65_015, replacement, 821) == GameControlSetupTransition.None,
            "Focus loss must discard success and reject readings from before the retry.");
        prompt.LoseForeground();
        Require(prompt.Phase == GameControlSetupPhase.Ready, "An in-flight check must stop on focus loss.");
        Require(prompt.TryStart(firstGame, 70_000, 850) &&
            prompt.Advance(76_000, replacement, null) == GameControlSetupTransition.TimedOut &&
            prompt.TimedOutWaitingForAxes && prompt.TryStart(firstGame, 76_001, 900),
            "A live retry without fresh axes must report missing readings and remain retryable.");
        prompt.ObserveGame(nextGame);
        Require(prompt.Phase == GameControlSetupPhase.Ready && prompt.IsVisible(true) &&
            !prompt.IsVisible(false), "A new game must restore the foreground-only action.");
        Require(!prompt.TryStart(firstGame, 76_002, 901), "An older game instance must not start a check.");
        Require(prompt.Advance(76_003, session, null) == GameControlSetupTransition.None &&
            prompt.Phase == GameControlSetupPhase.Ready, "A new game must not start a check automatically.");
    }

    private static void Require(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }
}
