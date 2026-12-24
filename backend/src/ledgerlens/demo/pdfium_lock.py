"""One process-wide lock for PDFium (M7.1 review).

PDFium is not thread-safe, even across different documents (pypdfium2's threading guidance), and
the API server runs requests and background jobs on several threads. Every demo code path that
opens a PDF with pypdfium2 holds ``PDFIUM`` until it has closed every native object: upload
inspection, the rules extractor's text and OCR rendering, field location and the live cost
estimate. Network calls never run under it.
"""

from threading import Lock

PDFIUM = Lock()
