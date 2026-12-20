/** The workspace a URL belongs to: "/w/12/invoices" -> 12; any other path -> null. */
export function workspaceOf(pathname: string): number | null {
  const match = /^\/w\/(\d+)(?:\/|$)/.exec(pathname);
  return match ? Number(match[1]) : null;
}
