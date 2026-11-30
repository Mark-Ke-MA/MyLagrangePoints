"""Load canonical hot files and explicitly active archive generations."""

from __future__ import annotations

import io
import hashlib
import json
import tarfile
from datetime import date
from pathlib import Path

from mqelite.archive.bundle import verify_archive
from mqelite.domain.l2 import L2Document, parse_legacy_l2
from mqelite.errors import ConflictError, StorageError, ValidationError
from mqelite.index.database import IndexedDocument
from mqelite.storage.layout import (
    PersonaLayout,
    is_canonical_hot_month_name,
    is_ignored_metadata_entry,
)


def _regular_bytes(layout: PersonaLayout, path: Path, *, max_bytes: int) -> bytes:
    layout.assert_safe(path)
    if path.is_symlink() or not path.is_file():
        raise StorageError("canonical source must be a regular non-symlink file")
    payload = path.read_bytes()
    if len(payload) > max_bytes:
        raise ValidationError("canonical source exceeds the size limit")
    return payload


def load_hot_documents(layout: PersonaLayout) -> list[IndexedDocument]:
    layout.initialize()
    documents: list[IndexedDocument] = []
    if not layout.hot_root.exists():
        return documents
    for month in sorted(layout.hot_root.iterdir()):
        if is_ignored_metadata_entry(month):
            continue
        layout.assert_safe(month)
        if month.is_symlink() or not month.is_dir() or not is_canonical_hot_month_name(month):
            raise StorageError("hot source tree contains an unsafe entry")
        for path in sorted(month.iterdir()):
            if is_ignored_metadata_entry(path):
                continue
            layout.assert_safe(path)
            if not path.name.endswith("_l2.json"):
                raise ValidationError("hot source tree contains an unexpected file")
            raw = _regular_bytes(layout, path, max_bytes=64 * 1024 * 1024)
            try:
                value = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise ValidationError("hot L2 is invalid JSON") from exc
            document = L2Document.from_dict(value, expected_agent_id=layout.persona_id)
            if path.name != f"{document.date.isoformat()}_l2.json" or month.name != document.date.strftime("%Y-%m"):
                raise ValidationError("hot L2 path and document date disagree")
            if raw != document.canonical_bytes():
                raise ValidationError("hot L2 is not canonical")
            documents.append(IndexedDocument.from_native(document))
    return documents


def load_active_archive_documents(layout: PersonaLayout) -> list[IndexedDocument]:
    pointer_path = layout.state_root / "archive-active.json"
    if not pointer_path.exists():
        return []
    pointer_raw = _regular_bytes(layout, pointer_path, max_bytes=1024 * 1024)
    try:
        pointer = json.loads(pointer_raw)
    except json.JSONDecodeError as exc:
        raise ValidationError("active archive pointer is invalid") from exc
    if (
        not isinstance(pointer, dict)
        or pointer.get("schema_version") != "mqelite.archive-active.v1"
        or pointer.get("persona_id") != layout.persona_id
        or not isinstance(pointer.get("months"), dict)
    ):
        raise ValidationError("active archive pointer has an invalid shape")
    documents: list[IndexedDocument] = []
    for month, entry in sorted(pointer["months"].items()):
        if not isinstance(month, str) or not isinstance(entry, dict) or not isinstance(entry.get("generation"), int):
            raise ValidationError("active archive pointer month entry is invalid")
        try:
            year, numeric_month = (int(part) for part in month.split("-"))
        except ValueError as exc:
            raise ValidationError("active archive pointer month is invalid") from exc
        generation = entry["generation"]
        tar_path = layout.archive_tar(year, numeric_month, generation)
        manifest_path = layout.archive_manifest(year, numeric_month, generation)
        tar_bytes = _regular_bytes(layout, tar_path, max_bytes=512 * 1024 * 1024)
        manifest_bytes = _regular_bytes(layout, manifest_path, max_bytes=1024 * 1024)
        if entry.get("manifest_sha256") != hashlib.sha256(manifest_bytes).hexdigest():
            raise ValidationError("active archive manifest pointer digest mismatch")
        manifest = verify_archive(tar_bytes, manifest_bytes, expected_persona_id=layout.persona_id)
        source_type = manifest["source_type"]
        with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:gz") as archive:
            for member in manifest["members"]:
                name = member["name"]
                payload = archive.extractfile(name).read()
                member_date = date.fromisoformat(Path(name).name[:10])
                if source_type == "native":
                    native = L2Document.from_dict(json.loads(payload), expected_agent_id=layout.persona_id)
                    documents.append(IndexedDocument.from_native(native, archive_generation=generation))
                elif source_type == "legacy_mqe":
                    legacy = parse_legacy_l2(payload, mapped_agent_id=layout.persona_id, member_name=name)
                    documents.append(IndexedDocument.from_legacy(legacy, archive_generation=generation))
                else:
                    try:
                        value = json.loads(payload)
                    except json.JSONDecodeError as exc:
                        raise ValidationError("mixed archive member is invalid JSON") from exc
                    if value.get("schema_version") == "mqelite.l2.v1":
                        native = L2Document.from_dict(value, expected_agent_id=layout.persona_id)
                        documents.append(IndexedDocument.from_native(native, archive_generation=generation))
                    else:
                        legacy = parse_legacy_l2(payload, mapped_agent_id=layout.persona_id, member_name=name)
                        documents.append(IndexedDocument.from_legacy(legacy, archive_generation=generation))
                if documents[-1].memory_date != member_date:
                    raise ValidationError("archive member path and document date disagree")
    return documents


def load_all_documents(layout: PersonaLayout) -> list[IndexedDocument]:
    combined = load_active_archive_documents(layout) + load_hot_documents(layout)
    by_date: dict[date, IndexedDocument] = {}
    for document in combined:
        prior = by_date.get(document.memory_date)
        if prior is not None:
            if prior.content_hash != document.content_hash:
                raise ConflictError("hot and active archive contain different content for one date")
            continue
        by_date[document.memory_date] = document
    return [by_date[key] for key in sorted(by_date)]
