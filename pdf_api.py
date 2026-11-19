"""Use the current PyMuPDF import; retain compatibility with older supported builds."""

try:
    import pymupdf as fitz
except ModuleNotFoundError as error:
    if error.name != "pymupdf":
        raise
    import fitz

__all__ = ["fitz"]
