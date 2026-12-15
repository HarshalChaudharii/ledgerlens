# PR #1 review: why the committed scans do not rebuild on Linux (2026-12-15)

**Scope:** a diagnosis only.
- No dataset, hash, test, generator or frozen pipeline was changed.
- No OCR, model or paid call was used.
- GPT's review files and the per-scan JSON reports stay outside the repository. Only this record and `font_experiment.py`, a read-only diagnostic, are committed.

**The problem (GPT, Linux x86-64, review of `39fb7ac`):**
- `test_committed_datasets_reproduce` fails for `tuning-extraction-v1` and `dev-extraction-v1`.
- All 66 ground-truth files and all 38 digital PDFs rebuild identically.
- All 28 scans rebuild with different pixels.
- Re-wrapping the committed JPEGs reproduces all 28 committed scan PDFs.
- With the same Tesseract, header fields and item codes were read correctly on 8/8 committed tuning scans, but on only 6/8 Linux rebuilds.

## Revision (2026-12-15, after GPT's Linux confirmation)

- **GPT's Linux run** independently confirmed the diagnosis. The fix is implemented as **ADR-0007**: v1 is frozen, with portable tests plus a `reference_env` check, and every future dataset embeds the pinned Liberation Sans fonts.
- **`font_experiment.py` now inspects every document,** all 66 digital and scanned. The first version read the fonts of the first scan only, which has no italic text. It now reports each style separately; `Helvetica-Oblique` (the notes) appears in 35 documents, including 18 of the 28 scans.

  | Style | Default mode on Windows | System fonts hidden |
  |---|---|---|
  | Helvetica | Arial `edfbd22a…`, 66 documents | Chrom Sans `a02339e9…` |
  | Helvetica-Bold | Arial `4d591998…`, 66 documents | Chrom Sans `7bdfa36d…` |
  | Helvetica-Oblique | Arial `4487a06c…` (`ariali.ttf`), 35 documents | Chrom Sans `7751cbef…` |

- **The stage results are unchanged:**
  - default mode: 28/28 rebuilt scans equal to the committed ones;
  - with system fonts hidden: 28/28 equal to Linux at every stage.

## Result

**Root cause, established experimentally:**
- The generator writes PDFs with the **non-embedded** standard fonts `Helvetica` and `Helvetica-Bold`.
- To rasterise a scan, PDFium must substitute a font, and the font it picks depends on the host:

| Host | Font PDFium uses for Helvetica / Helvetica-Bold | sha256 of the font data used |
|---|---|---|
| Windows 11, reference host | system **Arial 7.07**: `C:\Windows\Fonts\arial.ttf` / `arialbd.ttf` | `edfbd22a…` / `4d591998…` |
| GPT's Linux | PDFium's built-in fallback, **"Chrom Sans OTF"** | `a02339e9…` / `7bdfa36d…` (identical rasters to the Windows "nofonts" run; see below) |

**Everything after rasterisation is deterministic across the two hosts,** even though they differ in Python (3.13.18 vs 3.13.5) and libjpeg (8.0 vs 6.2).

### Evidence

`windows.json` comes from GPT's `scan_check.py`, run on the reference host with `--compare linux.json`:
- **Reproduction:** all 38 digital PDFs are equal, and all 28 rebuilt scan PDFs are equal to the committed ones.
- **First divergence:** for every one of the 28 scans, the first stage that differs from Linux is **`raster`**. The digital PDF bytes and the PDFium build (`159.0.8149.0`, pypdfium2 5.15.2) are the same on both hosts.

`font_experiment.py` (this folder), run on the same Windows host:

| Run | PDFium font for Helvetica | Rebuilt scans equal to committed | raster / degraded / JPEG / PDF equal to Linux |
|---|---|---|---|
| `--mode default` | Arial 7.07 (system) | **28/28** | 0 / 0 / 0 / 0 |
| `--mode nofonts` (system fonts hidden from PDFium) | Chrom Sans OTF (built-in) | 0/28 | **28 / 28 / 28 / 28** |

**What this shows:**
- **Changing only PDFium's font source turns the Windows output into the Linux output, byte for byte, at every stage.** The process, the Python, Pillow, libjpeg and the code all stayed the same.
- **Ruled out by this experiment:**
  - the JPEG library: identical pixels gave identical JPEG bytes under libjpeg 8.0 here and 6.2 on Linux;
  - the Python patch level;
  - the image degradation and PDF wrapping steps;
  - the digital PDF generation.

**Not established:**
- **Why GPT's Linux host fell back to the built-in font** (no installed fonts, or a fontconfig/PDFium mapping that found no candidate). Only the result is established: its rasters equal PDFium's built-in-fallback rasters.
- **Other Windows machines:** a Windows host with a different Arial version would very likely diverge too. That is an inference, not tested.
- **The OCR effect:** the 8/8 vs 6/8 OCR difference is GPT's measurement on tuning scans only. It is not a scored run.

## What this means for the existing evidence

- **The committed datasets are unaffected,** and so is every result measured on them. All runs read the committed bytes, which are hash-verified, and nothing is regenerated during an evaluation.
- **The v1 scans can only be regenerated on a host where PDFium substitutes these exact Arial 7.07 files.**
  - The generator's `environment()` record did not capture this dependency.
  - Arial is a Microsoft font and cannot be redistributed with the project, so the dependency cannot be pinned for v1.
- **A related uncontrolled variable (inference):**
  - The digital PDFs sent to the model are byte-identical everywhere.
  - How the provider rasterises their non-embedded fonts on its side cannot be observed.

## Proposal (needs approval: it changes the dataset-generation contract)

### For the frozen v1 datasets

Keep the bytes, the hashes and the exact `test_committed_datasets_reproduce` assertion.

1. **Document the reference environment:** PDFium `159.0.8149.0` (pypdfium2 5.15.2) substituting Windows Arial 7.07, with the two font hashes above.
2. **Make the test explain a failure:**
   - Before comparing, the test records which font PDFium substitutes.
   - On a non-reference host it still **fails**, never skips or passes, with a message naming the substitute font.
3. **Add cross-platform checks for the parts that are platform-independent,** so they are verified everywhere:
   - the ground truth;
   - the digital PDFs;
   - re-wrapping each committed JPEG reproduces the committed scan PDF.

**Consequence:** the full v1 scan rebuild stays verifiable only on the reference host. That is the honest status, because the original dependency cannot be pinned.

### For every future dataset (generator v2; recommended)

**Embed a pinned, redistributable font in every generated PDF.**
- **Font:** Liberation Sans Regular and Bold (SIL OFL 1.1, metric-compatible with Arial and Helvetica).
- **Mechanism:** fpdf2 `add_font`, which subsets the font into each PDF.
- **Benefits:**
  - scans then depend only on the pinned PDFium build and the font in the PDF, not on host fonts;
  - the digital PDFs a model provider receives also carry their own glyphs;
  - real invoices usually embed their fonts.
- **Costs:**
  - two font files and their licence are committed;
  - layouts must be re-checked, because the TrueType metrics differ slightly from the core Helvetica metrics;
  - the generator version is bumped;
  - the next datasets get new versions, which fits the already-planned new development dataset with T5–T6.
- **Verification:**
  - a single-host test renders each generated PDF twice, once with normal font lookup and once with system fonts hidden (`font_experiment.py`'s `nofonts` mechanism), and requires identical pixels. This fails for v1 PDFs today and must pass for v2;
  - then GPT rebuilds on Linux. No cross-platform claim is made before that.

### Alternatives considered

| Option | Why not recommended |
|---|---|
| Hide system fonts during rasterisation, so scans always use PDFium's built-in font | Smallest change, and shown here to reproduce Linux byte for byte. But it uses process-global PDFium state; the scan of an invoice would use different glyphs from its digital PDF; and the glyphs come from a minimal fallback font tied to the PDFium build. |
| A canonical rendering container | Adds infrastructure, and still depends on the fonts inside the image. It solves less than embedding. |
| Accept Linux hashes as an alternative | Explicitly ruled out: it hides a real, OCR-relevant difference. |

## Reproduce

From `backend/`, read-only, no key:

```
uv run python ../evaluations/results/2026-12-15-pr1-scan-reproducibility/font_experiment.py --mode default
uv run python ../evaluations/results/2026-12-15-pr1-scan-reproducibility/font_experiment.py --mode nofonts --compare <scan_check report from another host>
```

**Expected on the reference host:**
- `default`: 28/28 rebuilt scans equal to committed, and Arial reported for both fonts.
- `nofonts`: Chrom Sans OTF reported for both fonts.

**Expected on GPT's Linux host:** both modes should report Chrom Sans OTF and 0/28 equal to committed. That is a prediction for GPT to check.
