import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

AGENT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AGENT))
from new_fields import FieldSpecError, build, parse_type  # noqa: E402

NS = {"m": "http://soap.sforce.com/2006/04/metadata"}
F = "force-app/main/default/objects/Account/fields/Legacy_Health_Score__c.field-meta.xml"


def field(obj="Account", name="Legacy_Health_Score__c", typ="Number(3,0)", reason="health score"):
    return {"object": obj, "field_api_name": name, "type": typ, "reason": reason}


class ParseTypeTest(unittest.TestCase):
    def test_supported_types(self):
        self.assertEqual(parse_type("Number(3,0)"), {"type": "Number", "precision": 3, "scale": 0})
        self.assertEqual(parse_type("number(18, 2)")["scale"], 2)
        self.assertEqual(parse_type("Text(100)"), {"type": "Text", "length": 100})
        self.assertEqual(parse_type("Text")["length"], 255)
        for t in ("Checkbox", "Date", "DateTime", "Email", "Phone", "Url"):
            self.assertEqual(parse_type(t.lower())["type"], t)

    def test_unsupported_or_out_of_range_types_are_refused(self):
        for bad in ("", "Picklist", "Formula", "Lookup(Account)", "Text(256)", "Text(0)", "Number", "Number(19,0)", "Number(3,4)",
                    "Currency(10,2)", "Text(10); drop"):
            with self.assertRaises(FieldSpecError, msg=bad):
                parse_type(bad)


class BuildTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_valid_field_generates_a_field_file_and_a_permission_set(self):
        files, skipped = build({"proposed_new_fields": [field()]}, "0123456789ab", self.root)
        self.assertEqual(skipped, [])
        self.assertEqual(sorted(files), [F, "force-app/main/default/permissionsets/Acq_Fields_0123456789ab.permissionset-meta.xml"])
        f = ET.fromstring(files[F])
        get = lambda tag: f.find(f"m:{tag}", NS).text  # noqa: E731
        self.assertEqual((get("fullName"), get("type"), get("precision"), get("scale"), get("required")),
                         ("Legacy_Health_Score__c", "Number", "3", "0", "false"))
        self.assertEqual(get("label"), "Legacy Health Score")
        ps = ET.fromstring(files["force-app/main/default/permissionsets/Acq_Fields_0123456789ab.permissionset-meta.xml"])
        self.assertEqual([e.text for e in ps.findall(".//m:fieldPermissions/m:field", NS)], ["Account.Legacy_Health_Score__c"])
        self.assertEqual(ps.findall("m:userPermissions", NS), [])  # field-level security only, no system permissions

    def test_free_text_cannot_inject_xml(self):
        files, _ = build({"proposed_new_fields": [field(reason="x</description><required>true</required><description>y")]}, "0123456789ab", self.root)
        f = ET.fromstring(files[F])
        self.assertEqual(f.find("m:required", NS).text, "false")
        self.assertEqual(len(f.findall("m:description", NS)), 1)

    def test_bad_proposals_are_skipped_with_a_reason_not_generated(self):
        (self.root / "force-app/main/default/objects/Case/fields").mkdir(parents=True)
        (self.root / "force-app/main/default/objects/Case/fields/Existing__c.field-meta.xml").write_text("<x/>")
        plan = {"proposed_new_fields": [
            field(obj="User"), field(name="../../evil__c"), field(name="NoSuffix"), field(name="Has__Double__c"),
            field(typ="Picklist"), field(obj="Case", name="Existing__c"),
            field(name="A__c"), field(name="a__c"),  # the same name twice, case-insensitively
        ]}
        files, skipped = build(plan, "0123456789ab", self.root)
        self.assertEqual([k for k in files if "fields/" in k], ["force-app/main/default/objects/Account/fields/A__c.field-meta.xml"])
        why = {s["field"]: s["why"] for s in skipped}
        self.assertIn("object must be", why["User.Legacy_Health_Score__c"])
        self.assertIn("API name", why["Account.../../evil__c"])
        self.assertIn("API name", why["Account.NoSuffix"])
        self.assertIn("API name", why["Account.Has__Double__c"])
        self.assertIn("not supported", why["Account.Legacy_Health_Score__c"])
        self.assertIn("already exists", why["Case.Existing__c"])
        self.assertIn("twice", why["Account.a__c"])
        for path in files:
            self.assertNotIn("..", path)

    def test_at_most_five_new_fields_per_plan(self):
        files, skipped = build({"proposed_new_fields": [field(name=f"F{i}__c") for i in range(7)]}, "0123456789ab", self.root)
        self.assertEqual(len([k for k in files if "fields/" in k]), 5)
        self.assertEqual(len(skipped), 2)

    def test_no_proposals_means_no_files(self):
        self.assertEqual(build({"proposed_new_fields": []}, "0123456789ab", self.root), ({}, []))
        self.assertEqual(build({}, "0123456789ab", self.root), ({}, []))

    def test_the_generated_files_pass_the_compliance_gate(self):
        import subprocess
        files, _ = build({"proposed_new_fields": [field()]}, "0123456789ab", self.root)
        for rel, text in files.items():
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.root / rel).write_text(text)
        gate = AGENT.parents[0] / "scripts" / "compliance_gate.py"
        r = subprocess.run([sys.executable, str(gate), "--all"], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
