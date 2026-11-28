"""Turn a plan's proposed_new_fields into deployable Salesforce metadata, so the plan PR carries them.

The model never writes XML. It proposes {object, field_api_name, type, reason}; this module validates each
proposal against a small allowlist and generates the files from fixed templates. Anything it can't generate
safely is skipped and reported (the PR body lists it), never guessed at.

Generated, per plan (all new files; nothing existing is edited):
  force-app/main/default/objects/<Object>/fields/<Name>.field-meta.xml      one per accepted field
  force-app/main/default/permissionsets/Acq_Fields_<run_id>.permissionset-meta.xml
      field-level security only, no system permissions (the compliance gate would block those anyway)

Merging the PR to main deploys these through the same pipeline as any other metadata change.
"""
import re
from pathlib import Path
from xml.sax.saxutils import escape

OBJECTS = {"Account", "Contact", "Case"}
MAX_NEW_FIELDS = 5
NAME = re.compile(r"^[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)*__c$")
NS = "http://soap.sforce.com/2006/04/metadata"
PLAIN = {"date": "Date", "datetime": "DateTime", "email": "Email", "phone": "Phone", "url": "Url", "checkbox": "Checkbox"}
BASE = "force-app/main/default"


class FieldSpecError(ValueError):
    pass


def parse_type(raw: str) -> dict:
    """'Text(100)', 'Number(3,0)', 'Checkbox', ... -> {'type': ..., plus length or precision/scale}."""
    t = (raw or "").strip()
    m = re.fullmatch(r"(?i)text(?:\((\d{1,3})\))?", t)
    if m:
        n = int(m.group(1) or 255)
        if not 1 <= n <= 255:
            raise FieldSpecError(f"Text length must be 1-255, got {n}")
        return {"type": "Text", "length": n}
    m = re.fullmatch(r"(?i)number\((\d{1,2}),\s*(\d{1,2})\)", t)
    if m:
        p, s = int(m.group(1)), int(m.group(2))
        if not (1 <= p <= 18 and 0 <= s <= p):
            raise FieldSpecError(f"Number needs 1 <= precision <= 18 and 0 <= scale <= precision, got ({p},{s})")
        return {"type": "Number", "precision": p, "scale": s}
    if t.lower() in PLAIN:
        return {"type": PLAIN[t.lower()]}
    raise FieldSpecError(f"type {raw!r} is not supported (Text(n), Number(p,s), Checkbox, Date, DateTime, Email, Phone, Url)")


def _label(api_name: str) -> str:
    return api_name[:-3].replace("_", " ")[:40]


def field_xml(api_name: str, spec: dict, reason: str, run_id: str) -> str:
    desc = escape(f"{reason.strip()} (proposed by planning run {run_id})"[:255])
    body = [f"    <fullName>{api_name}</fullName>", f"    <label>{escape(_label(api_name))}</label>",
            f"    <description>{desc}</description>"]
    if spec["type"] == "Text":
        body.append(f"    <length>{spec['length']}</length>")
    elif spec["type"] == "Number":
        body += [f"    <precision>{spec['precision']}</precision>", f"    <scale>{spec['scale']}</scale>"]
    elif spec["type"] == "Checkbox":
        body.append("    <defaultValue>false</defaultValue>")
    body += ["    <required>false</required>", "    <trackTrending>false</trackTrending>", f"    <type>{spec['type']}</type>"]
    return ('<?xml version="1.0" encoding="UTF-8"?>\n' f'<CustomField xmlns="{NS}">\n' + "\n".join(body) + "\n</CustomField>\n")


def permset_xml(run_id: str, fields: list[str]) -> str:
    perms = "".join(f"    <fieldPermissions>\n        <editable>true</editable>\n        <field>{f}</field>\n"
                    f"        <readable>true</readable>\n    </fieldPermissions>\n" for f in fields)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n' f'<PermissionSet xmlns="{NS}">\n'
            f"    <description>Field access for the new fields proposed by planning run {run_id}. No system permissions.</description>\n"
            "    <hasActivationRequired>false</hasActivationRequired>\n"
            f"    <label>Acq Fields {run_id}</label>\n" + perms + "</PermissionSet>\n")


def build(plan: dict, run_id: str, repo_root) -> tuple[dict, list[dict]]:
    """Returns ({relative_path: file_text}, skipped). repo_root should be a checkout of the branch the PR targets,
    so 'field already exists' is judged against what is on main."""
    root = Path(repo_root)
    files, skipped, accepted, seen = {}, [], [], set()
    for f in plan.get("proposed_new_fields") or []:
        obj, name = str(f.get("object", "")), str(f.get("field_api_name", ""))
        ref = f"{obj}.{name}"
        try:
            if obj not in OBJECTS:
                raise FieldSpecError(f"object must be one of {sorted(OBJECTS)}")
            if not NAME.fullmatch(name) or len(name) - 3 > 40 or "__" in name[:-3]:
                raise FieldSpecError("API name must be Letters_And_Digits ending in __c (at most 40 characters before __c)")
            spec = parse_type(str(f.get("type", "")))
            if ref.lower() in seen:
                raise FieldSpecError("proposed twice in this plan")
            if (root / BASE / "objects" / obj / "fields" / f"{name}.field-meta.xml").exists():
                raise FieldSpecError("field already exists in the repository")
            if len(accepted) >= MAX_NEW_FIELDS:
                raise FieldSpecError(f"more than {MAX_NEW_FIELDS} new fields in one plan; split them across plans")
        except FieldSpecError as e:
            skipped.append({"field": ref, "why": str(e)})
            continue
        seen.add(ref.lower())
        accepted.append({"ref": ref, "type": f["type"]})
        files[f"{BASE}/objects/{obj}/fields/{name}.field-meta.xml"] = field_xml(name, spec, str(f.get("reason", "")), run_id)
    if accepted:
        files[f"{BASE}/permissionsets/Acq_Fields_{run_id}.permissionset-meta.xml"] = permset_xml(run_id, [a["ref"] for a in accepted])
    return files, skipped
