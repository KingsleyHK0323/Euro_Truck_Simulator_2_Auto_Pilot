# Euro Truck Simulator 2 Auto Pilot — Website

Source of the project website (GitHub Pages).

👉 https://kingsleyhk0323.github.io/Euro_Truck_Simulator_2_Auto_Pilot/

## Security and hosting

A production-only Content Security Policy (CSP) meta tag is configured for the current static site and blocks all JavaScript. Future interactive features require a reviewed policy change. Astro is configured to externalize stylesheets, and Markdown fenced code blocks have no syntax highlighting. This configuration has not yet been verified in an actual build or browser.

Security response headers must still be configured and verified on the future hosting service. See [Security headers](docs/security-headers.md).

The Pages workflow runs a repository-change guard, Astro and TypeScript checks, translation and script checks, dependency-license checks, and an npm audit. It checks built internal links and scans the generated artifact for secret patterns before upload. Manual workflow_dispatch runs are restricted to github-actions[bot]; dispatches by other actors fail the preflight guard. The link check skips absolute HTTP(S) links, and Gitleaks coverage depends on its rules and exclusions.

---

© Kingsley. Project-owned website source code is licensed under the [PolyForm Noncommercial License 1.0.0](LICENSE-CODE.md); project-owned website content, including text and images, is licensed under [CC BY-NC-SA 4.0](LICENSE). See [NOTICE](NOTICE) for license scope, attribution, third-party terms, and earlier-version information.

<!-- Edited by: Anthropic-Claude_Code -->
<!-- Edited by: OpenAI-Codex_Responsible: Website -->
<!-- Edited by: OpenAI-Codex_Website -->
<!-- Edited by: OpenAI-Codex_csp_review -->
