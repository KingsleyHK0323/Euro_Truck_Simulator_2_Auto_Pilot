// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_desktop_review
using ETS2AP.Ui;

internal static class GameControlSetupPromptChecks
{
    internal static void Run()
    {
        const long firstGame = 123;
        const long nextGame = 456;
        var prompt = new GameControlSetupPrompt();
        Require(!prompt.IsVisible(true), "A game must be identified before showing the prompt.");
        prompt.ObserveGame(firstGame);
        Require(prompt.Advance(12_500, false) == GameControlSetupTransition.None &&
            prompt.Phase == GameControlSetupPhase.Ready && prompt.IsVisible(true),
            "The first action must remain available after twelve seconds.");
        Require(!prompt.IsVisible(false), "Another foreground application must hide the prompt.");

        Require(prompt.TryStart(firstGame, 13_000), "The player must be able to start the check.");
        Require(!prompt.TryStart(firstGame, 13_001), "A pending check must not restart itself.");
        Require(prompt.Advance(18_999, false) == GameControlSetupTransition.None &&
            prompt.Phase == GameControlSetupPhase.Checking, "The check must retain its full timeout.");
        Require(prompt.Advance(19_000, false) == GameControlSetupTransition.TimedOut &&
            prompt.Phase == GameControlSetupPhase.Failed && prompt.IsVisible(true),
            "A timeout must display a clickable failure message.");
        Require(prompt.TryStart(firstGame, 19_001), "The player can retry immediately after a timeout.");
        Require(prompt.Advance(25_001, false) == GameControlSetupTransition.TimedOut,
            "A retry must have its own timeout.");
        Require(prompt.Advance(29_500, false) == GameControlSetupTransition.None &&
            prompt.Phase == GameControlSetupPhase.Failed, "The timeout message should remain briefly visible.");
        Require(prompt.Advance(29_501, false) == GameControlSetupTransition.None &&
            prompt.Phase == GameControlSetupPhase.Ready && prompt.IsVisible(true),
            "After the message, the prompt must return to a retryable action.");

        Require(prompt.TryStart(firstGame, 29_502), "The restored action must start another check.");
        Require(prompt.Advance(29_503, true) == GameControlSetupTransition.Connected &&
            prompt.Phase == GameControlSetupPhase.Succeeded && prompt.IsVisible(true),
            "A successful check should display confirmation.");
        Require(prompt.Advance(33_002, true) == GameControlSetupTransition.None && prompt.IsVisible(true),
            "Confirmation must remain visible for its full interval.");
        Require(prompt.Advance(33_003, true) == GameControlSetupTransition.None && !prompt.IsVisible(true),
            "Confirmation must hide after the interval without recording a duplicate transition.");
        Require(prompt.TryStart(firstGame, 33_004), "The shortcut can start a new check after hiding.");
        prompt.ObserveGame(nextGame);
        Require(prompt.Phase == GameControlSetupPhase.Ready && prompt.IsVisible(true) &&
            !prompt.IsVisible(false), "A new game must restore the foreground-only action.");
        Require(!prompt.TryStart(firstGame, 33_005), "An older game instance must not start a check.");
        Require(prompt.Advance(33_006, true) == GameControlSetupTransition.None &&
            prompt.Phase == GameControlSetupPhase.Ready, "A new game must not start a check automatically.");
    }

    private static void Require(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }
}
