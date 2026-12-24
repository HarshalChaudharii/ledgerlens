/** A route id: a positive integer, or null for anything else (never sent to the API). */
export function routeId(value: string): number | null {
  return /^[1-9]\d{0,9}$/.test(value) ? Number(value) : null;
}
