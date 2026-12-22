import json
from pathlib import Path
import unittest

from ops.check_governance import branch_findings


class GovernanceTests(unittest.TestCase):
    def test_branch_template_satisfies_audit(self):
        template = json.loads(
            (Path(__file__).parent / "governance/branch-ruleset.json").read_text()
        )
        self.assertEqual(branch_findings(template["rules"]), [])

    def test_missing_rules_are_reported(self):
        findings = branch_findings([])
        self.assertIn("pull_request", findings)
        self.assertIn("check nexus-quality", findings)
        self.assertIn("strict status checks", findings)

    def test_unreviewed_changes_are_reported(self):
        findings = branch_findings(
            [
                {
                    "type": "pull_request",
                    "parameters": {"required_approving_review_count": 0},
                }
            ]
        )
        self.assertIn("review approvals and thread resolution", findings)


if __name__ == "__main__":
    unittest.main()
