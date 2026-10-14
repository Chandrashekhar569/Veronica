import type { SVGProps } from "react";

type IconProps = SVGProps<SVGSVGElement>;

/* ── Knowledge (BookOpen) ─────────────────────────────── */
function KnowledgeIcon(props: IconProps) {
  return (
    <svg viewBox="0 0 24 24" fill="none" {...props}>
      <defs>
        <linearGradient
          id="ic-knowledge"
          x1="2"
          y1="3"
          x2="22"
          y2="21"
          gradientUnits="userSpaceOnUse"
        >
          <stop stopColor="#818CF8" />
          <stop offset="1" stopColor="#6366F1" />
        </linearGradient>
      </defs>
      <path
        d="M2 4a1 1 0 0 1 1-1h6a3 3 0 0 1 3 3v14a2 2 0 0 0-2-2H3a1 1 0 0 1-1-1V4Z"
        fill="url(#ic-knowledge)"
        fillOpacity=".25"
        stroke="url(#ic-knowledge)"
        strokeWidth="1.6"
        strokeLinejoin="round"
      />
      <path
        d="M22 4a1 1 0 0 0-1-1h-6a3 3 0 0 0-3 3v14a2 2 0 0 1 2-2h7a1 1 0 0 0 1-1V4Z"
        fill="url(#ic-knowledge)"
        fillOpacity=".15"
        stroke="url(#ic-knowledge)"
        strokeWidth="1.6"
        strokeLinejoin="round"
      />
      <path d="M6 7h3M6 10h3" stroke="#C7D2FE" strokeWidth="1.3" strokeLinecap="round" />
    </svg>
  );
}

/* ── Web Search (Globe) ───────────────────────────────── */
function WebSearchIcon(props: IconProps) {
  return (
    <svg viewBox="0 0 24 24" fill="none" {...props}>
      <defs>
        <linearGradient id="ic-web" x1="3" y1="3" x2="21" y2="21" gradientUnits="userSpaceOnUse">
          <stop stopColor="#38BDF8" />
          <stop offset="1" stopColor="#0EA5E9" />
        </linearGradient>
      </defs>
      <circle
        cx="12"
        cy="12"
        r="9.2"
        fill="url(#ic-web)"
        fillOpacity=".18"
        stroke="url(#ic-web)"
        strokeWidth="1.6"
      />
      <ellipse cx="12" cy="12" rx="4.5" ry="9.2" stroke="url(#ic-web)" strokeWidth="1.2" />
      <path d="M3.5 9h17M3.5 15h17" stroke="#7DD3FC" strokeWidth="1" strokeLinecap="round" />
    </svg>
  );
}

/* ── Mail (Envelope) ──────────────────────────────────── */
function MailIcon(props: IconProps) {
  return (
    <svg viewBox="0 0 24 24" fill="none" {...props}>
      <defs>
        <linearGradient id="ic-mail" x1="2" y1="4" x2="22" y2="20" gradientUnits="userSpaceOnUse">
          <stop stopColor="#FB923C" />
          <stop offset="1" stopColor="#F97316" />
        </linearGradient>
      </defs>
      <rect
        x="2.5"
        y="5"
        width="19"
        height="14"
        rx="2.5"
        fill="url(#ic-mail)"
        fillOpacity=".2"
        stroke="url(#ic-mail)"
        strokeWidth="1.6"
      />
      <path
        d="M3 6.5 12 13l9-6.5"
        stroke="#FDBA74"
        strokeWidth="1.4"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <circle cx="19" cy="7" r="2.5" fill="#EF4444" />
      <circle cx="19" cy="7" r="1" fill="#FCA5A5" />
    </svg>
  );
}

/* ── System Control (Monitor) ─────────────────────────── */
function SystemIcon(props: IconProps) {
  return (
    <svg viewBox="0 0 24 24" fill="none" {...props}>
      <defs>
        <linearGradient id="ic-sys" x1="3" y1="3" x2="21" y2="18" gradientUnits="userSpaceOnUse">
          <stop stopColor="#94A3B8" />
          <stop offset="1" stopColor="#64748B" />
        </linearGradient>
      </defs>
      <rect
        x="2.5"
        y="3.5"
        width="19"
        height="13"
        rx="2"
        fill="url(#ic-sys)"
        fillOpacity=".18"
        stroke="url(#ic-sys)"
        strokeWidth="1.6"
      />
      <path d="M8 20h8M12 16.5V20" stroke="url(#ic-sys)" strokeWidth="1.5" strokeLinecap="round" />
      <path
        d="M7 8l2.5 2.5L7 13"
        stroke="#38BDF8"
        strokeWidth="1.4"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path d="M12 13h4" stroke="#34D399" strokeWidth="1.3" strokeLinecap="round" />
    </svg>
  );
}

/* ── Coder (Code brackets) ────────────────────────────── */
function CoderIcon(props: IconProps) {
  return (
    <svg viewBox="0 0 24 24" fill="none" {...props}>
      <defs>
        <linearGradient id="ic-code" x1="2" y1="4" x2="22" y2="20" gradientUnits="userSpaceOnUse">
          <stop stopColor="#34D399" />
          <stop offset="1" stopColor="#10B981" />
        </linearGradient>
      </defs>
      <rect
        x="3"
        y="3.5"
        width="18"
        height="17"
        rx="2.5"
        fill="url(#ic-code)"
        fillOpacity=".12"
        stroke="url(#ic-code)"
        strokeWidth="1.4"
      />
      <path
        d="M9 8 5.5 12 9 16"
        stroke="#6EE7B7"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path
        d="M15 8l3.5 4L15 16"
        stroke="#6EE7B7"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path d="M13.2 6.5 10.8 17.5" stroke="#FBBF24" strokeWidth="1.2" strokeLinecap="round" />
    </svg>
  );
}

/* ── Office (Document) ────────────────────────────────── */
function OfficeIcon(props: IconProps) {
  return (
    <svg viewBox="0 0 24 24" fill="none" {...props}>
      <defs>
        <linearGradient id="ic-office" x1="4" y1="2" x2="20" y2="22" gradientUnits="userSpaceOnUse">
          <stop stopColor="#60A5FA" />
          <stop offset="1" stopColor="#3B82F6" />
        </linearGradient>
      </defs>
      <path
        d="M6 2.5h8.5L19.5 8v12.5a1.5 1.5 0 0 1-1.5 1.5H6a1.5 1.5 0 0 1-1.5-1.5v-16A1.5 1.5 0 0 1 6 2.5Z"
        fill="url(#ic-office)"
        fillOpacity=".18"
        stroke="url(#ic-office)"
        strokeWidth="1.5"
        strokeLinejoin="round"
      />
      <path d="M14 2.5V8h5.5" stroke="#93C5FD" strokeWidth="1.3" strokeLinejoin="round" />
      <path d="M8 13h8M8 16.5h5" stroke="#93C5FD" strokeWidth="1.2" strokeLinecap="round" />
      <rect x="8" y="9.5" width="3" height="2" rx=".5" fill="#FBBF24" fillOpacity=".8" />
    </svg>
  );
}

/* ── Weather (Sun + Cloud) ────────────────────────────── */
function WeatherIcon(props: IconProps) {
  return (
    <svg viewBox="0 0 24 24" fill="none" {...props}>
      <defs>
        <linearGradient id="ic-sun" x1="10" y1="2" x2="18" y2="12" gradientUnits="userSpaceOnUse">
          <stop stopColor="#FBBF24" />
          <stop offset="1" stopColor="#F59E0B" />
        </linearGradient>
        <linearGradient id="ic-cloud" x1="3" y1="12" x2="19" y2="22" gradientUnits="userSpaceOnUse">
          <stop stopColor="#94A3B8" />
          <stop offset="1" stopColor="#64748B" />
        </linearGradient>
      </defs>
      <circle cx="14" cy="8" r="4" fill="url(#ic-sun)" />
      <path
        d="M14 2.5v1M14 12.5v1M8.7 3.7l.7.7M18.6 3.7l-.7.7M8.7 12.3l.7-.7M18.6 12.3l-.7-.7M7.5 8h1M19.5 8h1"
        stroke="#FDE68A"
        strokeWidth="1.2"
        strokeLinecap="round"
      />
      <path
        d="M6.5 21.5h10a3 3 0 0 0 .5-5.96A4.5 4.5 0 0 0 8.5 14a4.5 4.5 0 0 0-4.5 4 2.5 2.5 0 0 0 2.5 3.5Z"
        fill="url(#ic-cloud)"
        fillOpacity=".3"
        stroke="url(#ic-cloud)"
        strokeWidth="1.4"
        strokeLinejoin="round"
      />
    </svg>
  );
}

/* ── Teacher (Graduation cap) ─────────────────────────── */
function TeacherIcon(props: IconProps) {
  return (
    <svg viewBox="0 0 24 24" fill="none" {...props}>
      <defs>
        <linearGradient id="ic-teach" x1="2" y1="7" x2="22" y2="20" gradientUnits="userSpaceOnUse">
          <stop stopColor="#C084FC" />
          <stop offset="1" stopColor="#A855F7" />
        </linearGradient>
      </defs>
      <path
        d="M12 3 1.5 8.5 12 14l10.5-5.5L12 3Z"
        fill="url(#ic-teach)"
        fillOpacity=".25"
        stroke="url(#ic-teach)"
        strokeWidth="1.5"
        strokeLinejoin="round"
      />
      <path
        d="M5 10.5v5.5c0 1.5 3.13 3 7 3s7-1.5 7-3v-5.5"
        stroke="url(#ic-teach)"
        strokeWidth="1.4"
        strokeLinejoin="round"
      />
      <path d="M22.5 8.5V16" stroke="#E9D5FF" strokeWidth="1.5" strokeLinecap="round" />
      <circle cx="22.5" cy="17" r="1" fill="#FBBF24" />
    </svg>
  );
}

/* ── Interviewer (Microphone) ─────────────────────────── */
function InterviewIcon(props: IconProps) {
  return (
    <svg viewBox="0 0 24 24" fill="none" {...props}>
      <defs>
        <linearGradient id="ic-mic" x1="8" y1="1" x2="16" y2="22" gradientUnits="userSpaceOnUse">
          <stop stopColor="#FB7185" />
          <stop offset="1" stopColor="#F43F5E" />
        </linearGradient>
      </defs>
      <rect
        x="8.5"
        y="2"
        width="7"
        height="12"
        rx="3.5"
        fill="url(#ic-mic)"
        fillOpacity=".22"
        stroke="url(#ic-mic)"
        strokeWidth="1.5"
      />
      <path
        d="M5 11a7 7 0 0 0 14 0"
        stroke="url(#ic-mic)"
        strokeWidth="1.5"
        strokeLinecap="round"
      />
      <path d="M12 18v4M8.5 22h7" stroke="#FDA4AF" strokeWidth="1.5" strokeLinecap="round" />
      <rect x="10" y="5" width="4" height="1.2" rx=".6" fill="#FCA5A5" fillOpacity=".7" />
      <rect x="10" y="7.5" width="4" height="1.2" rx=".6" fill="#FCA5A5" fillOpacity=".5" />
    </svg>
  );
}

/* ── Jobs / Naukri (Briefcase) ────────────────────────── */
function JobsIcon(props: IconProps) {
  return (
    <svg viewBox="0 0 24 24" fill="none" {...props}>
      <defs>
        <linearGradient id="ic-job" x1="2" y1="6" x2="22" y2="22" gradientUnits="userSpaceOnUse">
          <stop stopColor="#FBBF24" />
          <stop offset="1" stopColor="#F59E0B" />
        </linearGradient>
      </defs>
      <rect
        x="2.5"
        y="7.5"
        width="19"
        height="13"
        rx="2"
        fill="url(#ic-job)"
        fillOpacity=".2"
        stroke="url(#ic-job)"
        strokeWidth="1.5"
        strokeLinejoin="round"
      />
      <path
        d="M8 7.5V6a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v1.5"
        stroke="url(#ic-job)"
        strokeWidth="1.4"
      />
      <path d="M2.5 13h19" stroke="#FDE68A" strokeWidth="1" />
      <rect
        x="10"
        y="11.5"
        width="4"
        height="3"
        rx="1"
        fill="#FBBF24"
        stroke="#F59E0B"
        strokeWidth=".7"
      />
    </svg>
  );
}

/* ── YouTube Shorts (Play button) ─────────────────────── */
function YouTubeIcon(props: IconProps) {
  return (
    <svg viewBox="0 0 24 24" fill="none" {...props}>
      <defs>
        <linearGradient id="ic-yt" x1="2" y1="5" x2="22" y2="19" gradientUnits="userSpaceOnUse">
          <stop stopColor="#F87171" />
          <stop offset="1" stopColor="#EF4444" />
        </linearGradient>
      </defs>
      <rect
        x="2"
        y="5"
        width="20"
        height="14"
        rx="4"
        fill="url(#ic-yt)"
        fillOpacity=".22"
        stroke="url(#ic-yt)"
        strokeWidth="1.6"
      />
      <path
        d="M10 9v6l5-3-5-3Z"
        fill="#FECACA"
        stroke="#FECACA"
        strokeWidth="1"
        strokeLinejoin="round"
      />
    </svg>
  );
}

/* ── Teacher squad ─────────────────────────────────────── */
function squadGradient(id: string, from: string, to: string) {
  return (
    <defs>
      <linearGradient id={id} x1="2" y1="2" x2="22" y2="22" gradientUnits="userSpaceOnUse">
        <stop stopColor={from} />
        <stop offset="1" stopColor={to} />
      </linearGradient>
    </defs>
  );
}

/* Pronunciation (mouth + sound waves) */
function PronunciationIcon(props: IconProps) {
  return (
    <svg viewBox="0 0 24 24" fill="none" {...props}>
      {squadGradient("ic-pron", "#F472B6", "#EC4899")}
      <path
        d="M3 11c2.5-3 7.5-3 10 0-2.5 3.5-7.5 3.5-10 0Z"
        fill="url(#ic-pron)"
        fillOpacity=".25"
        stroke="url(#ic-pron)"
        strokeWidth="1.5"
        strokeLinejoin="round"
      />
      <path d="M3.5 11h9" stroke="#FBCFE8" strokeWidth="1.1" strokeLinecap="round" />
      <path
        d="M16 8.5a4 4 0 0 1 0 5M18.5 6a7.5 7.5 0 0 1 0 10"
        stroke="url(#ic-pron)"
        strokeWidth="1.5"
        strokeLinecap="round"
      />
    </svg>
  );
}

/* Fluency (waveform) */
function FluencyIcon(props: IconProps) {
  return (
    <svg viewBox="0 0 24 24" fill="none" {...props}>
      {squadGradient("ic-flu", "#22D3EE", "#06B6D4")}
      <rect x="2.5" y="4" width="19" height="16" rx="3" fill="url(#ic-flu)" fillOpacity=".12" />
      <path
        d="M5 12h1.5M8.5 9v6M11.5 6.5v11M14.5 9.5v5M17.5 8v8M19.5 12h0"
        stroke="url(#ic-flu)"
        strokeWidth="1.7"
        strokeLinecap="round"
      />
    </svg>
  );
}

/* Roleplay (two speech bubbles) */
function RoleplayIcon(props: IconProps) {
  return (
    <svg viewBox="0 0 24 24" fill="none" {...props}>
      {squadGradient("ic-role", "#FB923C", "#F97316")}
      <path
        d="M3 5.5A2.5 2.5 0 0 1 5.5 3h7A2.5 2.5 0 0 1 15 5.5v3a2.5 2.5 0 0 1-2.5 2.5H8l-3 2.5V11h0A2 2 0 0 1 3 9V5.5Z"
        fill="url(#ic-role)"
        fillOpacity=".25"
        stroke="url(#ic-role)"
        strokeWidth="1.4"
        strokeLinejoin="round"
      />
      <path
        d="M21 12.5A2.5 2.5 0 0 0 18.5 10H17v1a3.5 3.5 0 0 1-3.5 3.5H11v.5a2.5 2.5 0 0 0 2.5 2.5H16l3 2.5V17.4a2 2 0 0 0 2-1.9v-3Z"
        fill="url(#ic-role)"
        fillOpacity=".12"
        stroke="#FDBA74"
        strokeWidth="1.3"
        strokeLinejoin="round"
      />
    </svg>
  );
}

/* Vocabulary (flash cards) */
function VocabIcon(props: IconProps) {
  return (
    <svg viewBox="0 0 24 24" fill="none" {...props}>
      {squadGradient("ic-voc", "#A3E635", "#84CC16")}
      <rect
        x="6"
        y="3"
        width="15"
        height="11"
        rx="2"
        stroke="#D9F99D"
        strokeOpacity=".7"
        strokeWidth="1.2"
      />
      <rect
        x="3"
        y="8"
        width="15"
        height="12"
        rx="2"
        fill="url(#ic-voc)"
        fillOpacity=".22"
        stroke="url(#ic-voc)"
        strokeWidth="1.5"
      />
      <path
        d="m6.5 17 2-6 2 6M7.2 15h2.6M13 14.5h2.5"
        stroke="#ECFCCB"
        strokeWidth="1.3"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

/* Writing (pen nib over a line) */
function WritingIcon(props: IconProps) {
  return (
    <svg viewBox="0 0 24 24" fill="none" {...props}>
      {squadGradient("ic-wri", "#60A5FA", "#3B82F6")}
      <path
        d="M15.5 3.5 20.5 8.5 10 19l-6 1.5L5.5 14.5 15.5 3.5Z"
        fill="url(#ic-wri)"
        fillOpacity=".22"
        stroke="url(#ic-wri)"
        strokeWidth="1.5"
        strokeLinejoin="round"
      />
      <path d="m13.5 5.5 5 5" stroke="#BFDBFE" strokeWidth="1.2" />
      <path d="M13 21h8" stroke="#93C5FD" strokeWidth="1.4" strokeLinecap="round" />
    </svg>
  );
}

/* Progress Coach (rising chart with target) */
function CoachIcon(props: IconProps) {
  return (
    <svg viewBox="0 0 24 24" fill="none" {...props}>
      {squadGradient("ic-coach", "#FBBF24", "#F59E0B")}
      <rect
        x="2.5"
        y="3"
        width="19"
        height="18"
        rx="2.5"
        fill="url(#ic-coach)"
        fillOpacity=".14"
        stroke="url(#ic-coach)"
        strokeWidth="1.4"
      />
      <path
        d="m6 16 4-4 3 2.5L18 8"
        stroke="url(#ic-coach)"
        strokeWidth="1.7"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <circle cx="18" cy="8" r="1.6" fill="#FDE68A" />
    </svg>
  );
}

/* ── Fallback ─────────────────────────────────────────── */
function FallbackIcon(props: IconProps) {
  return (
    <svg viewBox="0 0 24 24" fill="none" {...props}>
      <circle
        cx="12"
        cy="12"
        r="9"
        fill="#818CF8"
        fillOpacity=".15"
        stroke="#818CF8"
        strokeWidth="1.5"
      />
      <circle cx="12" cy="12" r="3" fill="#818CF8" fillOpacity=".4" />
    </svg>
  );
}

/* ── Registry ─────────────────────────────────────────── */
type AgentIconComponent = (props: IconProps) => React.JSX.Element;

const AGENT_ICON_MAP: Record<string, AgentIconComponent> = {
  research: KnowledgeIcon,
  browser: WebSearchIcon,
  mail: MailIcon,
  system: SystemIcon,
  coder: CoderIcon,
  office: OfficeIcon,
  weather: WeatherIcon,
  teacher: TeacherIcon,
  interview: InterviewIcon,
  naukri: JobsIcon,
  youtube: YouTubeIcon,
  pronunciation: PronunciationIcon,
  fluency: FluencyIcon,
  roleplay: RoleplayIcon,
  vocab: VocabIcon,
  writing: WritingIcon,
  coach: CoachIcon,
};

export function getAgentIcon(agentId: string): AgentIconComponent {
  return AGENT_ICON_MAP[agentId] ?? FallbackIcon;
}
