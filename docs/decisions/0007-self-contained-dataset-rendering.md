# ADR-0007: Self-contained rendering for synthetic datasets; v1 stays frozen with a reference-environment check

- Status: Accepted (approved by the user and GPT in the PR #1 review, 2026-12-15)
- Date: 2026-12-15

## Context

The synthetic invoices of `tuning-extraction-v1` and `dev-extraction-v1` use the **non-embedded** core font Helvetica (regular, bold and oblique). To rasterise a scan, PDFium must substitute a font from the host (`evaluations/results/2026-12-15-pr1-scan-reproducibility/`):
- on the Windows reference host, Arial 7.07;
- on GPT's Linux host, PDFium's built-in Chrom Sans.

Every one of the 28 scans therefore had different pixels on Linux, and OCR results changed with them. Hiding the system fonts on Windows reproduced the Linux bytes exactly, which isolated the font as the only cause.

**Constraints:**
- **Recorded environment:** the generator's `environment()` record did not capture this dependency.
- **Licensing:** Arial is a Microsoft font, so it cannot be shipped with the project to pin it.
- **Frozen evidence:** the v1 datasets carry results that must not change.

GPT's review also found two weaknesses in generation:
- **Template membership:** the tuning design took its templates from the generator's `ALL_TEMPLATES`, so adding T5–T6 would have silently grown the frozen tuning set from 16 to 24 invoices.
- **Error handling:** the redraw loop caught every `ValueError`, so a font-integrity failure would have been retried 1,000 times and then reported as "no invoice fitted".

## Decision

1. **The v1 datasets stay frozen:** bytes, hashes, results and frozen pipelines are all unchanged. Their designs keep `fonts="core-helvetica"`, and they are the only designs allowed to (`FROZEN_CORE_FONT_DESIGNS`).
2. **Two levels of v1 verification, neither of them a skip:**
   - **Portable tests**, run by a default `pytest` on every host, verify everything that does not depend on host fonts:
     - pinned full fingerprints, recomputed from the committed files;
     - every manifest field except scan document hashes, regenerated;
     - ground-truth bytes and digital PDFs, regenerated;
     - scan parameters, digital source hashes and attempts;
     - each committed scan PDF equals the re-wrap of its own JPEG.
   - **The byte-exact rebuild** is marked `reference_env`:
     - It is deselected by default; pytest reports it as "deselected", never as passed.
     - It runs with `pnpm run check:reference`, **mandatory at every Windows handoff**.
     - It first checks the reference environment: PDFium `159.0.8149.0` draws Helvetica, Helvetica-Bold and Helvetica-Oblique with the pinned Arial 7.07 hashes.
     - Anywhere else it **fails** with that explanation.
3. **Every future dataset design embeds its fonts.**
   - **Fonts:** Liberation Sans 2.1.5 Regular, Bold and Italic (SIL OFL 1.1, metric-compatible with Arial and Helvetica). They are the unmodified files of the official upstream release, vendored in `backend/src/ledgerlens/synthetic/fonts/` with the licence and provenance. They ship in the wheel and the sdist.
   - **Rendering:** `render_pdf(..., fonts="embedded-liberation-sans")` embeds subsets of the files.
   - **Integrity:** each file's sha256 is verified before every render.
   - **Manifests:** they record the font set and the file hashes.
4. **A pinned-font failure stops generation immediately.**
   - `FontIntegrityError` is not a `ValueError`.
   - The fonts are verified once, before the first draw.
   - The redraw loop catches only `LayoutError`, the cell-overflow and second-page errors.
5. **Each design lists its own templates,** and its cells must use exactly them. v1's list is frozen as `("T1", "T2", "T3", "T4")`. A new template belongs in a new design.
6. **No cross-platform claim** is made for embedded rendering until it is independently verified on Linux.

## Consequences

**Benefits:**
- **v1 evidence:** it is preserved, and verifiable on any host except the scan pixels. Those are verifiable on the reference host, and the reason is explicit.
- **Embedded datasets:**
  - their scans depend only on the pinned PDFium build and the embedded font data;
  - a test renders embedded PDFs with and without system fonts and requires identical pixels;
  - the digital PDFs a model provider receives also carry their own glyphs.

**Costs and constraints:**
- **Repository size:** about 1.2 MB of font files.
- **PDF size:** each new PDF carries font subsets.
- **New datasets:** glyph shapes differ from v1's Arial rendering, so OCR behaviour may differ. A new dataset is new data, and results do not carry over.
- **Generator version:** `generator_version` stays `0.1.0`, because v1's byte-exact rebuild includes it. Embedded datasets are identified by their manifest's `rendering` block.

**Font provenance:** distribution copies are not interchangeable. Debian's 2.1.5 build has different glyph outlines in Regular and Italic, which would change scan pixels. Only the pinned upstream files are accepted.

## Alternatives considered

- **Hiding system fonts during rasterisation,** so that PDFium uses its built-in font. This is the smallest change, but it relies on process-global PDFium state, the scan's glyphs would differ from its digital PDF's, and the font is a minimal fallback tied to the PDFium build.
- **A canonical rendering container:** more infrastructure, and it is still font-dependent inside.
- **Accepting Linux hashes as an alternative:** rejected, because it hides a real, OCR-relevant difference.
