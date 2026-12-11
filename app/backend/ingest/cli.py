"""OCR and extract a contract PDF; optionally store and save it."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from app.backend.ingest.extract import extract
from app.backend.ingest.models import ContractExtraction
from app.backend.ingest.ocr import ocr_document
from app.backend.ingest.storage import store_pdf
from app.backend.ingest.write import save
from common.config import get_settings


def _print_extraction(
    extraction: ContractExtraction, warnings: list[str]
) -> None:
    header = extraction.header
    print("HEADER")
    for name, value in header.model_dump(exclude={"evidence"}).items():
        print(f"{name}: {value}")

    print("\nRATE TABLE")
    print(
        "service_code | description | unit | agreed_rate | valid_from | "
        "valid_to | clause_ref"
    )
    for row in extraction.rates:
        print(
            f"{row.service_code} | {row.description} | {row.unit} | "
            f"{row.agreed_rate} | {row.valid_from} | {row.valid_to} | "
            f"{row.clause_ref}"
        )

    print("\nCLAUSES")
    for clause in extraction.clauses:
        print(
            f"{clause.clause_ref} | {clause.clause_type} | page {clause.page} | "
            f"{clause.clause_text}"
        )

    print("\nWARNINGS")
    if warnings:
        for warning in warnings:
            print(f"- {warning}")
    else:
        print("none")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument(
        "--save",
        action="store_true",
        help="store the PDF in the data lake and write extracted rows to Iceberg",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        data = args.pdf.read_bytes()
    except OSError as exc:
        print(f"ERROR: cannot read {args.pdf}: {exc}", file=sys.stderr)
        return 1

    timings = {"store": 0.0, "ocr": 0.0, "extract": 0.0, "write": 0.0}
    try:
        started = time.perf_counter()
        pages = ocr_document(data)
        timings["ocr"] = time.perf_counter() - started

        started = time.perf_counter()
        extraction, warnings = extract(pages)
        timings["extract"] = time.perf_counter() - started
        _print_extraction(extraction, warnings)

        if args.save:
            started = time.perf_counter()
            storage_uri = store_pdf(data, extraction.header.contract_ref)
            timings["store"] = time.perf_counter() - started
            print(f"\nSOURCE PDF: {storage_uri}")

            started = time.perf_counter()
            result = save(
                extraction,
                storage_uri,
                get_settings().mistral_extract_model,
            )
            timings["write"] = time.perf_counter() - started
            saved_extraction = result["extraction"]
            print(
                "RESOLVED VENDOR_ID: "
                f"{saved_extraction.header.vendor_id}"
            )
            for warning in result["warnings"]:
                print(f"SAVE WARNING: {warning}")
            rows_written = result["rows_written"]
            print(
                "ROWS WRITTEN: "
                + " / ".join(str(value) for value in rows_written.values())
            )
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    finally:
        print(
            "\nTIMING seconds: "
            + " | ".join(f"{name}={value:.3f}" for name, value in timings.items())
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
