#!/usr/bin/env python3
"""Verify the genOS host's privacy manifest settings (GO-003). Standard library only.

Checks a manifest (the source manifest, or the *merged* manifest produced by
`:app:processDebugMainManifest`) and the backup rule files it references:

- No `<uses-permission>`/`<uses-permission-sdk-23>`, except AndroidX's
  signature-level `<package>.DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION`, which must
  be declared in the same manifest with `protectionLevel="signature"`.
- `<application>` sets `allowBackup="false"`, references both rule files and
  declares no `backupAgent`.
- `fullBackupContent` (Android 11 and lower) and both `<cloud-backup>` and
  `<device-transfer>` in `dataExtractionRules` (Android 12+) contain only
  `<exclude domain=D path="."/>` entries, and exclude every Auto Backup domain in
  DOMAINS. `<include>`, unknown elements or attributes, duplicates and missing
  domains fail.

Usage:
    python3 -I -B android/tools/check_backup_rules.py MANIFEST RES_XML_DIR
Exit 0 when compliant, 1 with one message per problem otherwise.
"""

from __future__ import annotations

import pathlib
import sys
import xml.etree.ElementTree as ET

ANDROID = "{http://schemas.android.com/apk/res/android}"
# Every domain accepted by <include>/<exclude> in fullBackupContent and
# dataExtractionRules (developer.android.com, "Back up user data with Auto Backup").
DOMAINS = {
    "root", "file", "database", "sharedpref", "external",
    "device_root", "device_file", "device_database", "device_sharedpref",
}
EXPECTED_REFS = {
    "dataExtractionRules": "@xml/data_extraction_rules",
    "fullBackupContent": "@xml/backup_rules",
}
MAX_BYTES = 1_000_000


def parse(path: pathlib.Path) -> ET.Element:
    data = path.read_bytes()
    if len(data) > MAX_BYTES:
        raise ValueError(f"{path}: larger than {MAX_BYTES} bytes")
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise ValueError(f"{path}: DOCTYPE/ENTITY declarations are not allowed")
    return ET.fromstring(data)


def check_excludes(section: ET.Element, where: str) -> list[str]:
    errors: list[str] = []
    if section.attrib:
        errors.append(f"{where}: unexpected attributes {sorted(section.attrib)}")
    seen: list[str] = []
    for child in section:
        if child.tag != "exclude":
            errors.append(f"{where}: only <exclude> is allowed, found <{child.tag}>")
            continue
        extra = set(child.attrib) - {"domain", "path"}
        if extra:
            errors.append(f"{where}: <exclude> has unexpected attributes {sorted(extra)}")
        domain = child.get("domain")
        if domain not in DOMAINS:
            errors.append(f"{where}: unknown domain {domain!r}")
            continue
        if child.get("path") != ".":
            errors.append(f"{where}: domain {domain!r} must exclude path \".\" (the whole domain)")
        seen.append(domain)
    duplicates = sorted({d for d in seen if seen.count(d) > 1})
    if duplicates:
        errors.append(f"{where}: duplicate domains {duplicates}")
    missing = sorted(DOMAINS - set(seen))
    if missing:
        errors.append(f"{where}: domains not excluded {missing}")
    return errors


def check_full_backup(root: ET.Element) -> list[str]:
    if root.tag != "full-backup-content":
        return [f"backup_rules.xml: root must be <full-backup-content>, found <{root.tag}>"]
    return check_excludes(root, "backup_rules.xml")


def check_data_extraction(root: ET.Element) -> list[str]:
    if root.tag != "data-extraction-rules":
        return [f"data_extraction_rules.xml: root must be <data-extraction-rules>, found <{root.tag}>"]
    errors: list[str] = []
    if root.attrib:
        errors.append(f"data_extraction_rules.xml: unexpected attributes {sorted(root.attrib)}")
    tags = [child.tag for child in root]
    if sorted(tags) != ["cloud-backup", "device-transfer"]:
        errors.append(f"data_extraction_rules.xml: needs exactly one <cloud-backup> and one <device-transfer>, found {tags}")
    for child in root:
        if child.tag in ("cloud-backup", "device-transfer"):
            errors.extend(check_excludes(child, f"data_extraction_rules.xml <{child.tag}>"))
    return errors


def check_manifest(root: ET.Element) -> tuple[list[str], dict[str, str]]:
    errors: list[str] = []
    package = root.get("package")
    declared_signature = {
        p.get(f"{ANDROID}name")
        for p in root.iter("permission")
        if p.get(f"{ANDROID}protectionLevel") == "signature"
    }
    allowed = {f"{package}.DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION"} & declared_signature if package else set()
    for tag in ("uses-permission", "uses-permission-sdk-23"):
        for perm in root.iter(tag):
            name = perm.get(f"{ANDROID}name")
            if name not in allowed:
                errors.append(f"manifest: <{tag}> {name!r} is not allowed (local-first, no permissions)")
    apps = root.findall("application")
    if len(apps) != 1:
        return errors + [f"manifest: expected one <application>, found {len(apps)}"], {}
    app = apps[0]
    if app.get(f"{ANDROID}allowBackup") != "false":
        errors.append('manifest: <application android:allowBackup> must be "false"')
    if app.get(f"{ANDROID}backupAgent") is not None:
        errors.append("manifest: <application android:backupAgent> is not allowed")
    refs = {}
    for attr, expected in EXPECTED_REFS.items():
        value = app.get(f"{ANDROID}{attr}")
        if value != expected:
            errors.append(f"manifest: android:{attr} must be {expected!r}, found {value!r}")
        refs[attr] = expected
    return errors, refs


def check(manifest_path: pathlib.Path, res_xml: pathlib.Path) -> list[str]:
    try:
        errors, refs = check_manifest(parse(manifest_path))
        rules = {
            "fullBackupContent": (res_xml / "backup_rules.xml", check_full_backup),
            "dataExtractionRules": (res_xml / "data_extraction_rules.xml", check_data_extraction),
        }
        for attr, (path, checker) in rules.items():
            if attr in refs:
                errors.extend(checker(parse(path)))
        return errors
    except (OSError, ValueError, ET.ParseError) as exc:
        return [f"cannot check: {exc}"]


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("usage: check_backup_rules.py MANIFEST RES_XML_DIR", file=sys.stderr)
        return 2
    errors = check(pathlib.Path(argv[1]), pathlib.Path(argv[2]))
    for error in errors:
        print(error, file=sys.stderr)
    if errors:
        return 1
    print(f"OK: no permissions; backup disabled; all {len(DOMAINS)} domains excluded from "
          "full backup, cloud backup and device transfer")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
