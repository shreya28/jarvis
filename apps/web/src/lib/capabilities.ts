/**
 * Build status of each capability, kept in step with docs/progress/MASTER_PROGRESS.md.
 * "live" only once the phase checkpoint has passed its tests. Update this file in the same
 * commit that completes a phase — never ahead of it.
 */
/** "ready" = built and tested, but switched on only once you give it your own credentials. */
export type CapabilityStatus = "live" | "ready" | "planned" | "blocked";
export type Capability = { name: string; phase: number; status: CapabilityStatus; note?: string };

export const CAPABILITIES: Capability[] = [
  { name: "Secure sign-in & sessions", phase: 1, status: "live" },
  { name: "Command centre & notifications", phase: 2, status: "live" },
  { name: "Conversation (local + cloud models)", phase: 3, status: "live" },
  { name: "Voice", phase: 4, status: "live" },
  { name: "Long-term memory", phase: 5, status: "live" },
  { name: "Agents", phase: 6, status: "live", note: "15 agents; integrations they need arrive in later phases" },
  { name: "Reliability", phase: 7, status: "live", note: "resumes interrupted agent runs; pauses failing models" },
  { name: "Collaborative workspace", phase: 8, status: "live", note: "documents, code, commands, preview and agents in one project" },
  { name: "JARVIS Forge", phase: 9, status: "live", note: "plans, builds and tests software milestone by milestone; you approve the plan" },
  { name: "Computer use", phase: 10, status: "live", note: "browser, apps, files and commands; off until you turn it on" },
  { name: "Gmail", phase: 11, status: "ready", note: "tested against a simulated Gmail; needs your own Google OAuth client" },
  { name: "GitHub", phase: 12, status: "ready", note: "tested against a simulated GitHub; needs your own GitHub App" },
  { name: "Finance", phase: 13, status: "live", note: "imports CSV and text-PDF statements you download; no bank connection; payments are prepared, never made" },
  { name: "Shopping (Swiggy)", phase: 14, status: "ready", note: "tested against a simulated Swiggy MCP server; live once you sign in with Swiggy; Blinkit blocked" },
  { name: "Career", phase: 15, status: "live", note: "reads public company job boards (Greenhouse, Lever, Ashby) and your LinkedIn data export; never applies or contacts anyone; LinkedIn API blocked" },
  { name: "Research & documents", phase: 16, status: "live", note: "papers from OpenAlex, Crossref and arXiv (no key needed), web search with your Brave key or Wikipedia; PDF, DOCX, XLSX, PPTX and Markdown in and out" },
  { name: "Tasks, reminders & briefings", phase: 16, status: "live", note: "daily briefings, weekly summaries and deadline alerts run only when you turn them on" },
  { name: "Google Calendar", phase: 16, status: "ready", note: "tested against a simulated Google Calendar; needs the calendar redirect URI on your Google OAuth client and your consent" },
  { name: "Background intelligence", phase: 18, status: "live", note: "monitors you configure, all off until you switch them on; email and GitHub monitors need those integrations connected" },
];

export type Integration = {
  id: string;
  name: string;
  description: string;
  phase: number;
  /** "provider" = built; live status comes from the API. "built" = has its own page (`href`). */
  status: "provider" | "built" | "planned" | "blocked";
  href?: string;
  requires: string;
};

/** Every integration and what it needs. Blocked = no authorised public API available to individuals. */
export const INTEGRATIONS: Integration[] = [
  { id: "ollama", name: "Ollama (local models)", description: "Private, on-device language models.", phase: 3, status: "provider", requires: "Ollama running on this machine" },
  { id: "gemini", name: "Google Gemini", description: "Cloud language model.", phase: 3, status: "provider", requires: "Your Gemini API key" },
  { id: "openrouter", name: "OpenRouter", description: "Access to many hosted models.", phase: 3, status: "provider", requires: "Your OpenRouter API key" },
  { id: "xai", name: "xAI Grok", description: "Cloud language model.", phase: 3, status: "provider", requires: "Your xAI API key" },
  { id: "gmail", name: "Gmail", description: "Read, triage and draft email. Sending always needs your approval.", phase: 11, status: "built", href: "/mail", requires: "Your own Google OAuth client and consent" },
  { id: "calendar", name: "Google Calendar", description: "Events on your primary calendar for briefings and scheduling. Guests are emailed only when you choose.", phase: 16, status: "built", href: "/productivity", requires: "Your Google OAuth client (the Gmail one) and calendar consent" },
  { id: "papers", name: "OpenAlex, Crossref & arXiv", description: "Academic paper search with the source of every record. Free and keyless; an OpenAlex key raises the daily budget.", phase: 16, status: "built", href: "/research", requires: "Nothing (optional: your free OpenAlex key)" },
  { id: "brave", name: "Brave Search", description: "General web search for research. Without a key JARVIS searches Wikipedia instead (set JARVIS_CONTACT for that).", phase: 16, status: "built", href: "/research", requires: "Your Brave Search API key (optional)" },
  { id: "github", name: "GitHub", description: "Analyse repositories, review pull requests, manage issues and branches. Merging always needs your approval.", phase: 12, status: "built", href: "/github", requires: "Your own GitHub App, installed on the repositories you choose" },
  { id: "statements", name: "Bank statements (CSV/PDF)", description: "Import statements you download. JARVIS never stores banking passwords, PINs or OTPs.", phase: 13, status: "built", href: "/finance", requires: "Files you choose to import" },
  { id: "googlepay", name: "Google Pay", description: "No API for personal transaction history. UPI payments appear in your bank statement; Google Pay's own statement download is not yet verified with JARVIS.", phase: 13, status: "blocked", requires: "None available to individuals" },
  { id: "account-aggregator", name: "Account Aggregator", description: "RBI's consent-based bank data sharing. Only regulated institutions can receive data, not personal apps.", phase: 13, status: "blocked", requires: "A licence as a regulated financial institution" },
  { id: "linkedin", name: "LinkedIn API", description: "Profile and job APIs are partner-only. Import your own LinkedIn data export on the Career page instead.", phase: 15, status: "blocked", requires: "LinkedIn partner access (not available to individuals)" },
  { id: "job-boards", name: "Company job boards", description: "Reads the public Greenhouse, Lever and Ashby boards of companies you follow. Read-only; applications are yours.", phase: 15, status: "built", href: "/career", requires: "Nothing: these boards are public" },
  { id: "swiggy", name: "Swiggy Instamart & Food", description: "Search, compare, lists, cart and orders through Swiggy's official MCP servers. Every order needs you to type PLACE ORDER.", phase: 14, status: "built", href: "/shopping", requires: "Your Swiggy sign-in on Swiggy's own page" },
  { id: "blinkit", name: "Blinkit", description: "No official API or MCP server. JARVIS does not scrape apps or websites.", phase: 14, status: "blocked", requires: "An official Blinkit API (none available)" },
];
