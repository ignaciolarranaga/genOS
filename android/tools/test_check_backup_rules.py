"""Tests for check_backup_rules.py using synthetic manifests (standard library only).

Run: python3 -I -B -m unittest discover -s android/tools -p 'test_*.py'
"""

import pathlib
import shutil
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import check_backup_rules as cbr  # noqa: E402

APP = HERE.parent / "app" / "src" / "main"
NS = 'xmlns:android="http://schemas.android.com/apk/res/android"'

# Shape of the merged manifest AGP produces: package attribute plus AndroidX's
# signature-level dynamic-receiver permission.
MERGED = f"""<?xml version="1.0" encoding="utf-8"?>
<manifest {NS} package="org.genos.shell">
    <permission android:name="org.genos.shell.DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION"
        android:protectionLevel="signature" />
    <uses-permission android:name="org.genos.shell.DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION" />
    <application android:allowBackup="false"
        android:dataExtractionRules="@xml/data_extraction_rules"
        android:fullBackupContent="@xml/backup_rules" />
</manifest>
"""


class BackupRulesTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = pathlib.Path(self._tmp.name)
        self.xml = self.tmp / "xml"
        shutil.copytree(APP / "res" / "xml", self.xml)
        self.manifest = self.tmp / "AndroidManifest.xml"
        self.manifest.write_text(MERGED)

    def tearDown(self):
        self._tmp.cleanup()

    def reset(self):
        self.tearDown()
        self.setUp()

    def errors(self):
        return cbr.check(self.manifest, self.xml)

    def assert_rejected(self, fragment):
        errors = self.errors()
        self.assertTrue(any(fragment in e for e in errors), errors)

    def edit(self, name, old, new, count=1):
        path = self.xml / name
        text = path.read_text()
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, count))

    def test_committed_source_manifest_and_rules_pass(self):
        self.assertEqual(cbr.check(APP / "AndroidManifest.xml", APP / "res" / "xml"), [])

    def test_synthetic_merged_manifest_passes(self):
        self.assertEqual(self.errors(), [])

    def test_every_domain_is_required_in_every_section(self):
        for name, sections in (("backup_rules.xml", 1), ("data_extraction_rules.xml", 2)):
            for domain in sorted(cbr.DOMAINS):
                for occurrence in range(sections):
                    with self.subTest(file=name, domain=domain, section=occurrence):
                        self.reset()
                        path = self.xml / name
                        line = f'<exclude domain="{domain}" path="." />'
                        parts = path.read_text().split(line)
                        self.assertEqual(len(parts), sections + 1)
                        parts[occurrence] += "<!-- removed -->" + parts.pop(occurrence + 1)
                        path.write_text(line.join(parts))
                        self.assert_rejected(f"domains not excluded ['{domain}']")

    def test_include_and_partial_paths_rejected(self):
        self.edit("data_extraction_rules.xml", "<device-transfer>",
                  '<device-transfer>\n<include domain="file" path="synthetic-notes.txt" />')
        self.assert_rejected("only <exclude> is allowed")
        self.reset()
        self.edit("backup_rules.xml", 'domain="database" path="."', 'domain="database" path="genos.db"')
        self.assert_rejected("must exclude path")
        self.reset()
        self.edit("data_extraction_rules.xml", 'domain="sharedpref" path="."', 'domain="sharedpref"')
        self.assert_rejected("must exclude path")

    def test_unknown_domain_attribute_and_duplicates_rejected(self):
        self.edit("backup_rules.xml", 'domain="root"', 'domain="cache"')
        self.assert_rejected("unknown domain 'cache'")
        self.reset()
        self.edit("backup_rules.xml", 'path="." />', 'path="." requireFlags="clientSideEncryption" />')
        self.assert_rejected("unexpected attributes")
        self.reset()
        self.edit("backup_rules.xml", '<exclude domain="root" path="." />',
                  '<exclude domain="root" path="." /><exclude domain="root" path="." />')
        self.assert_rejected("duplicate domains ['root']")

    def test_missing_device_transfer_section_rejected(self):
        path = self.xml / "data_extraction_rules.xml"
        text = path.read_text()
        start, end = text.index("<device-transfer>"), text.index("</device-transfer>") + len("</device-transfer>")
        path.write_text(text[:start] + text[end:])
        self.assert_rejected("exactly one <cloud-backup> and one <device-transfer>")

    def test_manifest_settings_enforced(self):
        cases = [
            ('android:allowBackup="false"', 'android:allowBackup="true"', "allowBackup"),
            ('android:allowBackup="false"', "", "allowBackup"),
            ('android:fullBackupContent="@xml/backup_rules"', 'android:fullBackupContent="@xml/other"',
             "fullBackupContent"),
            ('android:dataExtractionRules="@xml/data_extraction_rules"', "", "dataExtractionRules"),
            ("<application ", '<application android:backupAgent=".Agent" ', "backupAgent"),
        ]
        for old, new, fragment in cases:
            with self.subTest(fragment=fragment, new=new):
                self.manifest.write_text(MERGED.replace(old, new))
                self.assert_rejected(fragment)

    def test_permissions_rejected(self):
        for perm in ("android.permission.INTERNET", "android.permission.READ_CONTACTS",
                     "other.app.DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION"):
            with self.subTest(perm=perm):
                self.manifest.write_text(MERGED.replace(
                    "<application", f'<uses-permission android:name="{perm}" />\n    <application'))
                self.assert_rejected(f"'{perm}' is not allowed")
        # The AndroidX permission is only exempt while it is signature-level.
        self.manifest.write_text(MERGED.replace('android:protectionLevel="signature"',
                                                'android:protectionLevel="normal"'))
        self.assert_rejected("DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION' is not allowed")
        self.manifest.write_text(MERGED.replace("<application", '<uses-permission-sdk-23 '
                                                'android:name="android.permission.CAMERA" />\n<application'))
        self.assert_rejected("uses-permission-sdk-23")

    def test_entities_and_malformed_xml_fail_closed(self):
        self.manifest.write_text('<?xml version="1.0"?><!DOCTYPE m [<!ENTITY x "y">]><manifest/>')
        self.assert_rejected("DOCTYPE/ENTITY")
        self.manifest.write_text("<manifest")
        self.assert_rejected("cannot check")
        self.manifest.write_text(MERGED)
        (self.xml / "backup_rules.xml").unlink()
        self.assert_rejected("cannot check")


if __name__ == "__main__":
    unittest.main()
