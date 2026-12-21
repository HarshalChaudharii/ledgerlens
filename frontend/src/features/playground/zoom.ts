export const ZOOMS = [0.5, 0.75, 1, 1.25, 1.5, 2] as const;
export type Zoom = (typeof ZOOMS)[number];

/** The largest zoom, up to 100%, at which a page of ``pageWidth`` fits ``available`` pixels
 * (the smallest zoom when none fits, or 100% when nothing is measured yet). */
export function fitZoom(available: number, pageWidth: number | undefined): Zoom {
  if (!pageWidth || available <= 0) return 1;
  const fitting = ZOOMS.filter((z) => z <= 1 && pageWidth * z <= available);
  return fitting.at(-1) ?? ZOOMS[0];
}
