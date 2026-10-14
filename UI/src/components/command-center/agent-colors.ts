/**
 * Signature colour per agent. Drives the node glow, the connection beam and the
 * orb's outgoing energy, so you can tell *which* agent is working at a glance.
 * `h/s` feed canvas hsl() strings; `hex` is for CSS.
 */
export const AGENT_COLORS: Record<string, { hex: string; h: number; s: number }> = {
  research: { hex: "#818CF8", h: 235, s: 90 },
  browser: { hex: "#38BDF8", h: 199, s: 92 },
  mail: { hex: "#FB923C", h: 27, s: 96 },
  system: { hex: "#A3E635", h: 84, s: 80 },
  coder: { hex: "#34D399", h: 158, s: 70 },
  office: { hex: "#60A5FA", h: 213, s: 94 },
  weather: { hex: "#FBBF24", h: 43, s: 96 },
  teacher: { hex: "#C084FC", h: 270, s: 95 },
  interview: { hex: "#FB7185", h: 351, s: 94 },
  naukri: { hex: "#2DD4BF", h: 173, s: 66 },
  youtube: { hex: "#F87171", h: 0, s: 91 },
  // Teacher squad — only on stage with each other, so hues may repeat the main ring's.
  pronunciation: { hex: "#F472B6", h: 330, s: 86 },
  fluency: { hex: "#22D3EE", h: 188, s: 86 },
  roleplay: { hex: "#FB923C", h: 27, s: 96 },
  vocab: { hex: "#A3E635", h: 84, s: 80 },
  writing: { hex: "#60A5FA", h: 213, s: 94 },
  coach: { hex: "#FBBF24", h: 43, s: 96 },
};

export const colorFor = (id: string) => AGENT_COLORS[id] ?? { hex: "#38BDF8", h: 199, s: 92 };

/**
 * Clockwise from 12 o'clock. The orchestrator ring places agents in this order,
 * so related capabilities sit together and the two mode agents anchor the base.
 */
export const RING_ORDER = [
  // left arc, top to bottom
  "research",
  "browser",
  "weather",
  "naukri",
  "youtube",
  "mail",
  // right arc, top to bottom
  "coder",
  "system",
  "office",
  "teacher",
  "interview",
];
