"""Independent verification of stored ODD-001 documents."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from odd.constants import MAPPING_VERSION, PARSER_VERSION, SCHEMA_VERSION
from odd.errors import SourceNotFound
from odd.models import (
    NormalizedDocument,
    SourceIdentity,
    VerificationCheck,
    VerificationResult,
)
from odd.parsers.spl.parser import SPLParser
from odd.provenance.canonical import canonical_json_bytes, canonical_normalized_json_bytes
from odd.provenance.hashing import sha256_bytes
from odd.provenance.section_hash import section_sha256
from odd.storage.sqlite import SQLiteRepository


class Verifier:
    """Recompute hashes, relations, and deterministic parser output."""

    def __init__(self, repository: SQLiteRepository, parser: SPLParser | None = None) -> None:
        self.repository = repository
        self.parser = parser or SPLParser()

    def verify(self, document_id: str) -> VerificationResult:
        document = self.repository.get_document(document_id)
        source = self.repository.get_source_record(document_id)
        if document is None or source is None:
            raise SourceNotFound(
                "normalized document was not found", details={"document_id": document_id}
            )

        checks: list[VerificationCheck] = []
        required = (
            "authority",
            "provider",
            "jurisdiction",
            "source_document_id",
            "source_version",
            "retrieved_at",
            "raw_sha256",
            "raw_path",
            "metadata_path",
        )
        missing = [name for name in required if not source.get(name)]
        checks.append(
            VerificationCheck(
                name="required_provenance",
                ok=not missing,
                message="all required provenance fields are present"
                if not missing
                else f"missing fields: {', '.join(missing)}",
            )
        )

        raw_bytes: bytes | None = None
        raw_path = self.repository.locate_raw_file(source, "raw_path")
        try:
            raw_bytes = raw_path.read_bytes()
            actual_hash = sha256_bytes(raw_bytes)
            raw_ok = actual_hash == source["raw_sha256"]
            raw_message = (
                f"raw SHA-256 verified: {actual_hash}"
                if raw_ok
                else f"raw SHA-256 mismatch: expected {source['raw_sha256']}, got {actual_hash}"
            )
            if str(raw_path) != str(source["raw_path"]):
                raw_message += f" (read from {raw_path}; stored path {source['raw_path']})"
        except OSError as exc:
            raw_ok = False
            raw_message = f"raw source could not be read: {exc}"
        checks.append(VerificationCheck("raw_sha256", raw_ok, raw_message))

        metadata_ok, metadata_message = _verify_metadata(
            source, self.repository.locate_raw_file(source, "metadata_path")
        )
        checks.append(VerificationCheck("raw_metadata", metadata_ok, metadata_message))

        try:
            sections = self.repository.get_sections(document_id)
            mismatches = []
            for section in sections:
                actual = section_sha256(
                    source_section_code=section["source_section_code"],
                    original_heading=section["original_heading"],
                    original_text=section["original_text"],
                    structured_content=section["structured_content"],
                )
                if actual != section["section_sha256"]:
                    mismatches.append(section["section_id"])
            section_ok = not mismatches
            section_message = (
                f"verified {len(sections)} source-section SHA-256 values"
                if section_ok
                else f"section hash mismatch: {', '.join(mismatches)}"
            )
        except Exception as exc:  # verification must report each failed check
            sections = []
            section_ok = False
            section_message = f"section verification failed: {exc}"
        checks.append(VerificationCheck("section_sha256", section_ok, section_message))

        try:
            integrity = self.repository.integrity_checks(document_id)
            referential_ok = (
                not integrity["foreign_key_violations"]
                and integrity["orphan_mapping_count"] == 0
                and integrity["cross_document_parent_count"] == 0
                and integrity["document_count"] == 1
            )
            checks.append(
                VerificationCheck(
                    "referential_integrity",
                    referential_ok,
                    "foreign keys and document relationships verified"
                    if referential_ok
                    else f"referential integrity details: {integrity}",
                )
            )
            database_ok = integrity["integrity_check"] == "ok"
            checks.append(
                VerificationCheck(
                    "database_consistency",
                    database_ok,
                    f"SQLite integrity_check: {integrity['integrity_check']}",
                )
            )
        except Exception as exc:
            checks.append(
                VerificationCheck("referential_integrity", False, f"check failed: {exc}")
            )
            checks.append(
                VerificationCheck("database_consistency", False, f"check failed: {exc}")
            )

        deterministic_ok = False
        deterministic_message = "raw source unavailable"
        parsed: NormalizedDocument | None = None
        if raw_bytes is not None and raw_ok:
            versions_match = (
                document["parser_version"] == PARSER_VERSION
                and document["schema_version"] == SCHEMA_VERSION
                and document["mapping_version"] == MAPPING_VERSION
            )
            if not versions_match:
                deterministic_message = "stored parser/schema/mapping versions are unsupported"
            else:
                try:
                    identity = SourceIdentity(
                        authority=str(source["authority"]),
                        provider=str(source["provider"]),
                        jurisdiction=str(source["jurisdiction"]),
                        source_document_id=str(source["source_document_id"]),
                        source_version=str(source["source_version"]),
                        source_url=str(source["source_url"]) if source["source_url"] else None,
                        retrieved_at=datetime.fromisoformat(
                            str(source["retrieved_at"]).replace("Z", "+00:00")
                        ),
                        raw_sha256=str(source["raw_sha256"]),
                    )
                    parsed = self.parser.parse(raw_bytes, identity)
                    reproduced = canonical_normalized_json_bytes(parsed)
                    stored = self.repository.get_normalized_bytes(document_id)
                    deterministic_ok = stored == reproduced
                    deterministic_message = (
                        "canonical normalized JSON reproduced byte-for-byte"
                        if deterministic_ok
                        else "reproduced normalized JSON differs from the stored bytes"
                    )
                except Exception as exc:
                    deterministic_message = f"deterministic reproduction failed: {exc}"
        checks.append(
            VerificationCheck(
                "deterministic_normalization",
                deterministic_ok,
                deterministic_message,
            )
        )
        # The rows that show, get_sections and diffs serve are a second copy of
        # the document. Compare them with the normalized document reproduced
        # above; it equals the stored normalized_json only when that check passed
        # (#54 K2).
        if parsed is None or not deterministic_ok:
            served_ok, served_message = False, "normalized document was not reproduced"
        else:
            try:
                served_ok, served_message = _verify_served_read_model(
                    parsed, document, self.repository.get_sections(document_id)
                )
            except Exception as exc:
                served_ok, served_message = False, f"served read model check failed: {exc}"
        checks.append(VerificationCheck("served_read_model", served_ok, served_message))
        return VerificationResult(
            document_id=document_id,
            ok=all(item.ok for item in checks),
            checks=tuple(checks),
        )


def _verify_metadata(source: dict[str, Any], metadata_path: Path) -> tuple[bool, str]:
    try:
        payload = json.loads(metadata_path.read_bytes())
        identity = payload["source_identity"]
        expected = {
            "authority": source["authority"],
            "jurisdiction": source["jurisdiction"],
            "provider": source["provider"],
            "raw_sha256": source["raw_sha256"],
            "source_document_id": source["source_document_id"],
            "source_version": source["source_version"],
        }
        mismatches = [key for key, value in expected.items() if identity.get(key) != value]
        if mismatches:
            return False, f"metadata identity mismatch: {', '.join(mismatches)}"
        return True, "immutable raw metadata matches the database source identity"
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        return False, f"raw metadata verification failed: {exc}"


def _verify_served_read_model(
    normalized: NormalizedDocument,
    document: dict[str, Any],
    sections: list[dict[str, Any]],
) -> tuple[bool, str]:
    """Compare the served document, product, concept and section rows."""

    expected = _expected_read_model(normalized)
    served = _served_read_model(document, sections)
    differing = [
        key
        for key in expected
        if canonical_json_bytes(expected[key]) != canonical_json_bytes(served[key])
    ]
    if differing:
        return False, f"served rows differ from the normalized document: {', '.join(differing)}"
    return True, f"served document and {len(sections)} section rows match the normalized document"


def _expected_read_model(normalized: NormalizedDocument) -> dict[str, Any]:
    document = normalized.document
    mappings: dict[str, list[dict[str, Any]]] = {}
    for mapping in normalized.semantic_mappings:
        mappings.setdefault(mapping.section_id, []).append(
            {
                "normalized_concept": mapping.normalized_concept,
                "mapping_method": mapping.mapping_method,
                "mapping_version": mapping.mapping_version,
                "confidence": mapping.confidence,
                "deterministic_status": mapping.deterministic_status,
            }
        )
    return {
        "title": document.title,
        "document_type": document.document_type,
        "language": document.language,
        "effective_date": document.effective_date.isoformat()
        if document.effective_date
        else None,
        "source_instance_id": document.source_instance_id,
        "generic_name": document.generic_name,
        "brand_names": list(document.brand_names),
        "dosage_forms": list(document.dosage_forms),
        "routes": list(document.routes),
        "active_ingredients": list(document.active_ingredients),
        "versions": [document.parser_version, document.schema_version, document.mapping_version],
        "products": [
            {
                "product_id": product.product_id,
                "brand_name": product.brand_name,
                "dosage_form": product.dosage_form,
                "route": product.route,
                "sequence_index": product.sequence_index,
            }
            for product in sorted(normalized.products, key=lambda item: item.sequence_index)
        ],
        "concept_statuses": sorted(
            (
                {
                    "normalized_concept": item.normalized_concept,
                    "status": item.status.value,
                    "section_ids": list(item.section_ids),
                }
                for item in normalized.concept_statuses
            ),
            key=lambda item: str(item["normalized_concept"]),
        ),
        "sections": [
            {
                "section_id": section.section_id,
                "sequence_index": section.sequence_index,
                "source_section_code": section.source_section_code,
                "original_heading": section.original_heading,
                "original_text": section.original_text,
                "section_sha256": section.section_sha256,
                "source_locator": section.source_locator,
                "parent_section_id": section.parent_section_id,
                "depth": section.depth,
                "content_status": section.content_status.value,
                "structured_content": section.structured_content,
                "semantic_mappings": sorted(
                    mappings.get(section.section_id, []),
                    key=lambda item: (
                        str(item["normalized_concept"]),
                        str(item["mapping_version"]),
                    ),
                ),
            }
            for section in sorted(normalized.sections, key=lambda item: item.sequence_index)
        ],
    }


def _served_read_model(
    document: dict[str, Any], sections: list[dict[str, Any]]
) -> dict[str, Any]:
    return {
        "title": document["title"],
        "document_type": document["document_type"],
        "language": document["language"],
        "effective_date": document["effective_date"],
        "source_instance_id": document["source_instance_id"],
        "generic_name": document["generic_name"],
        "brand_names": document["brand_names"],
        "dosage_forms": document["dosage_forms"],
        "routes": document["routes"],
        "active_ingredients": document["active_ingredients"],
        "versions": [
            document["parser_version"],
            document["schema_version"],
            document["mapping_version"],
        ],
        "products": document["products"],
        "concept_statuses": document["concept_statuses"],
        "sections": [
            {
                "section_id": item["section_id"],
                "sequence_index": item["sequence_index"],
                "source_section_code": item["source_section_code"],
                "original_heading": item["original_heading"],
                "original_text": item["original_text"],
                "section_sha256": item["section_sha256"],
                "source_locator": item["source_locator"],
                "parent_section_id": item["parent_section_id"],
                "depth": item["depth"],
                "content_status": item["content_status"],
                "structured_content": item["structured_content"],
                "semantic_mappings": item["semantic_mappings"],
            }
            for item in sections
        ],
    }
