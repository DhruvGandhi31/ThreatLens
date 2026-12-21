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
