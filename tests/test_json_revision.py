"""Exercise the JSON creator and revision fields through their actual JS handlers."""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from core.content_adapters import (
    apply_json_field_updates,
    compose_json_from_selected_groups,
    extract_json_change_groups,
)
from core.review_service import ReviewService


ROOT = Path(__file__).resolve().parents[1]
JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")
BASE = {
    "threshold": 5, "sample_id": "0012", "flag": "false", "empty": None,
    "text": "null", "display.name": "flat", "display": {"name": "nested"},
    "long_id": 9007199254740993, "enabled": True, "tags": [1, "1"],
}


def form_request(source, scope, edits):
    # Bind the real click/input listeners to a minimal DOM. Capture the JSON
    # request at the fetch boundary before handing it to ReviewService below.
    review_js = (ROOT / "ui/review.js").read_text(encoding="utf-8")
    review_js = review_js.replace(
        "  return {\n    init,",
        "  return { state, prepareCreatorFromCurrentFile, syncSelectionFromDetail, bindEvents, init,",
    )
    harness = """
const docText = %s, scope = %s, edits = %s;
const window = { VibeDocHost: { getState() { return {currentFile:"params.json", currentRawText:docText}; } } };
const document = { getElementById() { return null; } };
let request = null, error = "";
function fetch(url, opts) { request = JSON.parse(opts.body); return new Promise(() => {}); }
""" % (json.dumps(source), json.dumps(scope), json.dumps(edits))
    harness += review_js + """
const review = window.VibeReview;
const state = review.state;
if (scope === "creator") {
  review.prepareCreatorFromCurrentFile();
} else {
  state.selectedProposalId = "test";
  state.detail = {proposal: {content_kind: "json_config"}, candidate_text: docText,
                  revision: {diff_payload: {structured_ok:true}}};
  review.syncSelectionFromDetail();
}
const btn = {addEventListener(name, cb) { this[name] = cb; }};
const inputs = Object.keys(JSON.parse(docText)).map(key => ({
  key, getAttribute() { return key; }, addEventListener(name, cb) { this[name] = cb; },
  setCustomValidity(message) { error = message; }, reportValidity() {}
}));
const buttonId = scope === "creator" ? "#btn-rev-do-create" : "#btn-submit-json-revise";
const root = {
  querySelector(name) { return name === buttonId ? btn : null; },
  querySelectorAll(name) { return name === "[data-" + scope + "-json-key]" ? inputs : []; }
};
review.bindEvents(root);
for (const [key, text] of edits) {
  const input = inputs.find(item => item.key === key);
  input.value = text;
  input.input();
}
btn.click();
(typeof print === "function" ? print : console.log)(JSON.stringify({request, error}));
"""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "field-test.js"
        path.write_text(harness, encoding="utf-8")
        runtime = str(JSC) if JSC.exists() else shutil.which("node")
        if not runtime:
            raise unittest.SkipTest("Requires JavaScriptCore or Node")
        return json.loads(subprocess.check_output([runtime, str(path)], encoding="utf-8"))


class JsonRevisionTests(unittest.TestCase):
    def test_creator_and_revision_only_submit_edited_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "workspace"
            workspace.mkdir()
            target = workspace / "params.json"
            source = json.dumps(BASE)
            target.write_text(source, encoding="utf-8")
            service = ReviewService(workspace, data_dir=Path(tmp) / "data")
            create = form_request(source, "creator", [["threshold", "6"]])["request"]
            self.assertEqual(create["field_updates"], {"threshold": 6})
            proposal = service.create_proposal(target_path=target.name, field_updates=create["field_updates"])
            self.assertEqual(json.loads(proposal["candidate_text"]), dict(BASE, threshold=6))

            edits = [["flag", "true"], ["flag", "false"], ["threshold", "7"]]
            revise = form_request(proposal["candidate_text"], "revise", edits)["request"]
            self.assertEqual(revise["field_updates"], {"threshold": 7})
            revised = service.revise_proposal(proposal["proposal"]["proposal_id"], field_updates=revise["field_updates"])
            self.assertEqual(json.loads(revised["candidate_text"]), dict(BASE, threshold=7))
            self.assertEqual([g["object_id"] for g in revised["revision"]["change_groups"]], ["$.threshold"])
            self.assertEqual(target.read_text(encoding="utf-8"), source)

    def test_edited_values_remain_typed_and_invalid_types_do_not_submit(self):
        source = json.dumps(BASE)
        edits = [["display.name", "new"], ["sample_id", "0005"], ["flag", "true"], ["text", "  null  "],
                 ["enabled", "false"], ["tags", '[2, "3"]']]
        payload = form_request(source, "revise", edits)["request"]["field_updates"]
        _, actual = apply_json_field_updates(source, payload)
        expected = dict(BASE, sample_id="0005", flag="true", text="  null  ", enabled=False, tags=[2, "3"])
        expected["display.name"] = "new"
        self.assertEqual(actual, expected)
        for key, text in [
            ("threshold", "true"), ("enabled", "1"), ("empty", "0"), ("tags", "{}"),
            ("threshold", "9007199254740993"), ("tags", "[1e999]"),
        ]:
            with self.subTest(key=key):
                result = form_request(source, "creator", [[key, text]])
                self.assertIsNone(result["request"])
                self.assertTrue(result["error"])
        self.assertIsNone(form_request(source, "revise", [["threshold", "5"]])["request"])

    def test_legacy_paths_and_literal_keys_have_distinct_diff_scope_and_selection(self):
        original = {"display.name": "one", "display": {"name": "two", 'plain."key]': 1}, "": 0}
        base = json.dumps(original)
        for path in ("display.name", "$.display.name"):
            _, updated = apply_json_field_updates(base, {path: "changed"})
            self.assertEqual(updated["display"]["name"], "changed")
            self.assertEqual(updated["display.name"], "one")
        literal = '$["display.name"]'
        quoted = '$.display[' + json.dumps('plain."key]') + ']'
        candidate, changed = apply_json_field_updates(base, {literal: "edited", quoted: 2, '$[""]': 1})
        self.assertEqual(changed, {"display.name": "edited", "display": {"name": "two", 'plain."key]': 2}, "": 1})
        groups, diff = extract_json_change_groups(base, candidate, "params.json", allowed_objects=[literal])
        self.assertEqual([g["object_id"] for g in groups], [literal, quoted, '$[""]'])
        self.assertEqual([g["out_of_scope"] for g in groups], [False, True, True])
        self.assertEqual(diff["unmodified_fields"], [])
        selected = compose_json_from_selected_groups(base, groups, [groups[0]["group_id"]])
        self.assertEqual(json.loads(selected), {**original, "display.name": "edited"})
        groups, _ = extract_json_change_groups(base, '{"display": {"name":"two"}}', "params.json")
        selected = compose_json_from_selected_groups(base, groups, [g["group_id"] for g in groups])
        self.assertEqual(json.loads(selected), {"display": {"name": "two"}})


if __name__ == "__main__":
    unittest.main()
