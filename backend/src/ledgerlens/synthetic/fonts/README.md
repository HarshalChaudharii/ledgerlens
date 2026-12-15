# Embedded fonts for synthetic invoices (generator v2 rendering)

These are Liberation Sans 2.1.5 Regular, Bold and Italic: the unmodified files from the official upstream release. They are licensed under the SIL Open Font License 1.1; see [LICENSE](LICENSE), copied unchanged from the release.

**Provenance:**
- Release asset: `liberation-fonts-ttf-2.1.5.tar.gz`, from https://github.com/liberationfonts/liberation-fonts/releases (asset URL `https://github.com/liberationfonts/liberation-fonts/files/7261482/liberation-fonts-ttf-2.1.5.tar.gz`), sha256 `7191c669bf38899f73a2094ed00f7b800553364f90e2637010a69c0e268f25d0`. Downloaded 2026-12-15.

| File | sha256 (pinned in `ledgerlens.synthetic.render.EMBEDDED_FONTS`) |
|---|---|
| `LiberationSans-Regular.ttf` | `76d04c18ea243f426b7de1f3ad208e927008f961dc5945e5aad352d0dfde8ee8` |
| `LiberationSans-Bold.ttf` | `788abee4c806d660e8aee46689dd8540cd4bb98da03dcc9d171ce3efd99a9173` |
| `LiberationSans-Italic.ttf` | `e5bae5c4cde31f22142753855f4f8fb86da6ff39955ed3c0a11248b0d16948b0` |

**Use:**
- Dataset designs that select `fonts="embedded-liberation-sans"` embed subsets of these files in every generated PDF. A scan's pixels then depend on the pinned PDFium build and these files, not on the host's fonts (ADR-0007).
- The v1 datasets keep the non-embedded core Helvetica. They are frozen and do not use these files.
- The renderer verifies every file's hash before rendering. A mismatch stops generation immediately.

**Do not use a distribution's repackaged copy.** Debian's build of 2.1.5, for example, has different glyph outlines in Regular and Italic, which would change scan pixels.
