import {
  Activity,
  Bell,
  BookOpenText,
  Bot,
  Brain,
  Briefcase,
  CalendarCheck,
  FolderGit2,
  GitPullRequest,
  Hammer,
  IndianRupee,
  LayoutDashboard,
  Mail,
  MousePointerClick,
  MessagesSquare,
  PlugZap,
  Radar,
  Settings,
  ShoppingCart,
  type LucideIcon,
} from "lucide-react";

export type NavItem = { href: string; label: string; icon: LucideIcon; description: string; keywords?: string };

export const NAV_PRIMARY: NavItem[] = [
  { href: "/", label: "Command centre", icon: LayoutDashboard, description: "Status, briefing and recent activity" },
  { href: "/conversations", label: "Conversations", icon: MessagesSquare, description: "Talk to JARVIS", keywords: "chat" },
  { href: "/agents", label: "Agents", icon: Bot, description: "Agent registry and runs" },
  { href: "/workspace", label: "Workspace", icon: FolderGit2, description: "Documents and code with the agents", keywords: "editor code files terminal preview project" },
  { href: "/forge", label: "Forge", icon: Hammer, description: "Plan, build and test software with role agents", keywords: "build software engineer milestones" },
  { href: "/computer", label: "Computer", icon: MousePointerClick, description: "Computer use: browser, apps, files and commands", keywords: "browser desktop automation apps screen stop" },
  { href: "/mail", label: "Mail", icon: Mail, description: "Gmail: triage, summaries, drafts and follow-ups", keywords: "email gmail inbox reply draft" },
  { href: "/github", label: "GitHub", icon: GitPullRequest, description: "Repositories, pull request reviews, issues and branches", keywords: "github repo pull request review issue branch merge commit" },
  { href: "/finance", label: "Finance", icon: IndianRupee, description: "Spending, budgets, subscriptions and savings goals from your statements", keywords: "money budget spending expenses statement upi bank subscriptions savings" },
  { href: "/shopping", label: "Shopping", icon: ShoppingCart, description: "Swiggy Instamart and Food: search, compare, lists, cart and orders", keywords: "swiggy instamart grocery food order cart compare price list blinkit" },
  { href: "/career", label: "Career", icon: Briefcase, description: "Internships and jobs from company boards, resumes, applications and interview prep", keywords: "career job internship resume cv cover letter linkedin application interview stipend" },
  { href: "/research", label: "Research", icon: BookOpenText, description: "Papers and web sources, citations, literature reviews and reports", keywords: "research paper academic citation literature review report pdf docx xlsx pptx document" },
  { href: "/productivity", label: "Productivity", icon: CalendarCheck, description: "Briefing, tasks, reminders, deadlines and Google Calendar", keywords: "calendar task todo reminder deadline briefing weekly schedule plan" },
  { href: "/proactive", label: "Proactive", icon: Radar, description: "Background monitors: briefings, mail, GitHub, deadlines, internships, budgets and websites", keywords: "monitor background briefing alert watch website quiet hours schedule notify" },
  { href: "/memory", label: "Memory", icon: Brain, description: "What JARVIS remembers", keywords: "facts knowledge" },
  { href: "/integrations", label: "Integrations", icon: PlugZap, description: "Connected services", keywords: "gmail github calendar" },
];

export const NAV_SECONDARY: NavItem[] = [
  { href: "/activity", label: "Activity", icon: Activity, description: "Everything that happened", keywords: "history audit log" },
  { href: "/notifications", label: "Notifications", icon: Bell, description: "Alerts and updates" },
  { href: "/settings", label: "Settings", icon: Settings, description: "Preferences, sessions and security", keywords: "theme preferences" },
];

export const NAV_ALL = [...NAV_PRIMARY, ...NAV_SECONDARY];

export function isActive(pathname: string, href: string): boolean {
  return href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(href + "/");
}
