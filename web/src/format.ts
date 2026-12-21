/** An ISO timestamp as "2026-12-20 00:00 UTC". */
export function utc(iso: string): string {
  const moment = new Date(iso);
  if (Number.isNaN(moment.getTime())) return iso;
  return `${moment.toISOString().slice(0, 16).replace("T", " ")} UTC`;
}

/** "command_and_control" as "command and control". */
export function words(code: string): string {
  return code.replaceAll("_", " ");
}

/** "command_and_control" as "Command and control". */
export function sentence(code: string): string {
  const text = words(code);
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export const STATUS_LABEL = {
  pending: "Waiting for review",
  approved: "Approved",
  rejected: "Rejected",
} as const;
