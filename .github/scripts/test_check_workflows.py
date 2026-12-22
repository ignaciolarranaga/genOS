"""Unit tests for check_workflows.py (standard library only).

Run: python3 -I -B -m unittest discover -s .github/scripts -p 'test_*.py'
"""

import pathlib
import sys
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import check_workflows  # noqa: E402

PIN = "actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683"

GOOD = f"""name: ok
on:
  pull_request:
  push:
    branches: [main]
permissions:
  contents: read
jobs:
  build:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      - uses: {PIN} # v4.2.2
        with:
          persist-credentials: false
      - name: Test
        run: |
          echo "hello"
"""


def errors_for(text):
    return check_workflows.check_text("wf.yml", text)


class WorkflowPolicyTest(unittest.TestCase):
    def assert_rejected(self, text, fragment):
        errors = errors_for(text)
        self.assertTrue(any(fragment in e for e in errors), f"expected {fragment!r} in {errors}")

    def test_good_workflow_passes(self):
        self.assertEqual(errors_for(GOOD), [])

    def test_repository_workflows_pass(self):
        workflows = HERE.parent / "workflows"
        for path in sorted(workflows.glob("*.yml")):
            with self.subTest(path=path.name):
                self.assertEqual(check_workflows.check_text(path.name, path.read_text(encoding="utf-8")), [])

    def test_tag_pinned_action_rejected(self):
        self.assert_rejected(GOOD.replace(PIN, "actions/checkout@v4"), "full 40-char commit SHA")

    def test_short_sha_rejected(self):
        self.assert_rejected(GOOD.replace(PIN, "actions/checkout@11bd719"), "full 40-char commit SHA")

    def test_docker_action_rejected(self):
        self.assert_rejected(GOOD.replace(PIN, "docker://alpine:3"), "docker://")

    def test_pull_request_target_rejected(self):
        self.assert_rejected(GOOD.replace("  pull_request:\n", "  pull_request_target:\n"), "pull_request_target")

    def test_inline_pull_request_target_rejected(self):
        text = GOOD.replace("on:\n  pull_request:\n  push:\n    branches: [main]\n", "on: [push, pull_request_target]\n")
        self.assert_rejected(text, "pull_request_target")

    def test_workflow_run_rejected(self):
        self.assert_rejected(GOOD.replace("  push:\n", "  workflow_run:\n"), "workflow_run")

    def test_missing_permissions_rejected(self):
        self.assert_rejected(GOOD.replace("permissions:\n  contents: read\n", ""), "top-level 'permissions:'")

    def test_write_permission_rejected(self):
        self.assert_rejected(GOOD.replace("contents: read", "contents: write"), "write permission")

    def test_write_all_rejected(self):
        self.assert_rejected(GOOD.replace("permissions:\n  contents: read", "permissions: write-all"), "write permission")

    def test_self_hosted_rejected(self):
        self.assert_rejected(GOOD.replace("ubuntu-latest", "[self-hosted, linux]"), "self-hosted")

    def test_secret_reference_rejected(self):
        text = GOOD.replace('echo "hello"', 'echo "${{ secrets.DEPLOY_KEY }}"')
        self.assert_rejected(text, "secrets")

    def test_persist_credentials_required(self):
        self.assert_rejected(GOOD.replace("        with:\n          persist-credentials: false\n", ""), "persist-credentials")

    def test_timeout_required(self):
        self.assert_rejected(GOOD.replace("    timeout-minutes: 10\n", ""), "timeout-minutes")

    def test_untrusted_context_in_block_run_rejected(self):
        text = GOOD.replace('echo "hello"', 'echo "${{ github.event.pull_request.title }}"')
        self.assert_rejected(text, "untrusted github context")

    def test_untrusted_context_in_inline_run_rejected(self):
        text = GOOD.replace('        run: |\n          echo "hello"\n', "        run: echo ${{ github.head_ref }}\n")
        self.assert_rejected(text, "untrusted github context")

    def test_untrusted_context_via_env_allowed(self):
        text = GOOD.replace(
            '        run: |\n          echo "hello"\n',
            '        env:\n          TITLE: ${{ github.event.pull_request.title }}\n        run: |\n          echo "$TITLE"\n',
        )
        self.assertEqual(errors_for(text), [])

    # Quoting and alternate syntax must not bypass the rules.
    def test_quoted_trigger_rejected(self):
        self.assert_rejected(GOOD.replace("  pull_request:\n", '  "pull_request_target":\n'), "pull_request_target")

    def test_quoted_inline_trigger_list_rejected(self):
        text = GOOD.replace("on:\n  pull_request:\n  push:\n    branches: [main]\n", 'on: ["pull_request_target"]\n')
        self.assert_rejected(text, "pull_request_target")

    def test_quoted_write_permission_rejected(self):
        self.assert_rejected(GOOD.replace("contents: read", "contents: 'write'"), "write permission")

    def test_flow_mapping_rejected_as_unsupported(self):
        self.assert_rejected(GOOD.replace("permissions:\n  contents: read", "permissions: { contents: write }"), "unsupported")

    def test_quoted_uses_key_rejected(self):
        self.assert_rejected(GOOD.replace(f"- uses: {PIN}", '- "uses": actions/checkout@v4'), "full 40-char commit SHA")

    def test_quoted_unpinned_ref_rejected(self):
        self.assert_rejected(GOOD.replace(f"- uses: {PIN}", "- uses: 'actions/checkout@v4'"), "full 40-char commit SHA")

    def test_secret_bracket_syntax_rejected(self):
        self.assert_rejected(GOOD.replace('echo "hello"', "echo \"${{ secrets['DEPLOY_KEY'] }}\""), "secrets")

    def test_secrets_inherit_rejected(self):
        self.assert_rejected(GOOD.replace("    timeout-minutes: 10\n", "    timeout-minutes: 10\n    secrets: inherit\n"), "secrets")

    def test_secret_next_to_github_token_rejected(self):
        text = GOOD.replace('echo "hello"', 'echo "${{ secrets.GITHUB_TOKEN }} ${{ secrets.DEPLOY_KEY }}"')
        self.assert_rejected(text, "secrets")

    def test_tojson_secrets_rejected(self):
        self.assert_rejected(GOOD.replace('echo "hello"', 'echo "${{ toJSON(secrets) }}"'), "secrets")

    def test_github_token_alone_allowed(self):
        text = GOOD.replace("        run: |\n", "        env:\n          TOKEN: ${{ secrets.GITHUB_TOKEN }}\n        run: |\n")
        self.assertEqual(errors_for(text), [])

    # --- Structural / fail-closed cases (review: bind checks to jobs/steps,
    # reject unsupported YAML instead of guessing) ---
    def test_value_on_next_line_rejected(self):
        self.assert_rejected(GOOD.replace("  contents: read", "  contents:\n    write"), "unsupported")

    def test_anchor_and_alias_rejected(self):
        text = GOOD.replace("permissions:\n  contents: read", "permissions: &p\n  contents: read")
        self.assert_rejected(text, "unsupported")
        self.assert_rejected(GOOD.replace("    timeout-minutes: 10\n", "    timeout-minutes: *t\n"), "unsupported")

    def test_tag_rejected(self):
        self.assert_rejected(GOOD.replace("contents: read", "contents: !!str write"), "unsupported")

    def test_multi_document_rejected(self):
        self.assert_rejected(GOOD + "---\npermissions: write-all\n", "unsupported")

    def test_duplicate_key_rejected(self):
        self.assert_rejected(GOOD.replace("permissions:\n  contents: read\n", "permissions:\n  contents: read\n  contents: write\n"), "duplicate")

    def test_merge_key_rejected(self):
        self.assert_rejected(GOOD.replace("  contents: read", "  <<: x"), "unsupported")

    def test_tab_indentation_rejected(self):
        self.assert_rejected(GOOD.replace("  contents: read", "\tcontents: read"), "unsupported")

    def test_quoted_permissions_key_still_checked(self):
        self.assert_rejected(GOOD.replace("permissions:\n  contents: read", '"permissions":\n  contents: write'), "write permission")

    def test_scalar_write_all_rejected(self):
        self.assert_rejected(GOOD.replace("permissions:\n  contents: read", "permissions: write-all"), "write permission")

    def test_read_all_scalar_rejected(self):
        self.assert_rejected(GOOD.replace("permissions:\n  contents: read", "permissions: read-all"), "permissions must be")

    def test_job_level_write_permission_rejected(self):
        text = GOOD.replace("    timeout-minutes: 10\n", "    timeout-minutes: 10\n    permissions:\n      pull-requests: write\n")
        self.assert_rejected(text, "write permission")

    def test_persist_credentials_bound_to_each_checkout_step(self):
        # Two checkouts, one compliant, plus a stray persist-credentials elsewhere:
        # a line-counting check would pass; a per-step check must not.
        text = GOOD.replace(
            '      - name: Test\n',
            f"      - uses: {PIN}\n      - name: Stray\n        run: echo ok\n        with:\n          persist-credentials: false\n      - name: Test\n",
        )
        self.assert_rejected(text, "persist-credentials")

    def test_timeout_bound_to_each_job(self):
        text = GOOD + "  second:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n        timeout-minutes: 5\n"
        self.assert_rejected(text, "job 'second': every job must set")

    def test_reusable_workflow_job_rejected(self):
        text = GOOD + "  reuse:\n    uses: org/repo/.github/workflows/x.yml@v1\n"
        self.assert_rejected(text, "key 'uses' is not allowed")

    def test_container_job_rejected(self):
        text = GOOD.replace("    timeout-minutes: 10\n", "    timeout-minutes: 10\n    container: node:20\n")
        self.assert_rejected(text, "key 'container' is not allowed")

    def test_unknown_event_rejected(self):
        self.assert_rejected(GOOD.replace("  push:\n", "  issue_comment:\n"), "not in the reviewed allowlist")

    def test_expression_runner_label_rejected(self):
        self.assert_rejected(GOOD.replace("ubuntu-latest", "${{ matrix.os }}"), "not an allowed GitHub-hosted label")

    def test_unknown_top_level_key_rejected(self):
        self.assert_rejected(GOOD.replace("permissions:\n", "x-extra: 1\npermissions:\n"), "top-level key")

    def test_unknown_step_key_rejected(self):
        self.assert_rejected(GOOD.replace("        run: |\n", "        shell-override: x\n        run: |\n"), "step key")

    def test_step_with_uses_and_run_rejected(self):
        self.assert_rejected(GOOD.replace("      - name: Test\n", f"      - name: Test\n        uses: {PIN}\n"), "exactly one")

    def test_comment_cannot_fake_a_pin(self):
        self.assert_rejected(GOOD.replace(f"- uses: {PIN} # v4.2.2", f"- uses: actions/checkout@v4 #@{PIN.split('@')[1]}"), "full 40-char commit SHA")

    def test_bracket_context_access_in_run_rejected(self):
        self.assert_rejected(GOOD.replace('echo "hello"', "echo \"${{ github['head_ref'] }}\""), "untrusted github context")

    def test_folded_block_run_checked(self):
        text = GOOD.replace('        run: |\n          echo "hello"\n', "        run: >\n          echo ${{ github.event.issue.title }}\n")
        self.assert_rejected(text, "untrusted github context")

    def test_secrets_key_anywhere_rejected(self):
        self.assert_rejected(GOOD.replace("        with:\n", "        with:\n          token: ${{ secrets.PAT }}\n"), "secrets")

    # --- Review round 3: ambiguous encodings, expressions, masking settings ---
    def test_escape_sequence_in_double_quotes_rejected(self):
        # "\u0073ecrets" would decode to "secrets" in a YAML loader.
        self.assert_rejected(GOOD.replace("        with:\n", '        with:\n          token: "${{ \\u0073ecrets.PAT }}"\n'), "escape sequences")

    def test_escaped_write_permission_rejected(self):
        self.assert_rejected(GOOD.replace("contents: read", 'contents: "\\x77rite"'), "escape sequences")

    def test_non_ascii_scalar_rejected(self):
        self.assert_rejected(GOOD.replace("contents: read", "contents: re\u0430d"), "non-ASCII")

    def test_case_colliding_keys_rejected(self):
        text = GOOD.replace("          persist-credentials: false\n", "          persist-credentials: false\n          PERSIST-CREDENTIALS: true\n")
        self.assert_rejected(text, "case-insensitively")

    def test_case_variant_top_level_key_rejected(self):
        self.assert_rejected(GOOD.replace("permissions:\n  contents: read\n", "Permissions:\n  contents: read\n"), "top-level key")

    def test_any_expression_in_run_rejected(self):
        self.assert_rejected(GOOD.replace('echo "hello"', 'echo "${{ toJSON(github) }}"'), "expressions are not allowed in run")
        self.assert_rejected(GOOD.replace('echo "hello"', 'echo "${{ inputs.name }}"'), "expressions are not allowed in run")

    def test_untrusted_context_in_env_allowed_but_not_in_run(self):
        ok = GOOD.replace("        run: |\n", "        env:\n          T: ${{ github.event.pull_request.title }}\n        run: |\n")
        self.assertEqual(errors_for(ok), [])

    def test_step_continue_on_error_rejected(self):
        self.assert_rejected(GOOD.replace("        run: |\n", "        continue-on-error: true\n        run: |\n"), "step key 'continue-on-error'")

    def test_job_continue_on_error_rejected(self):
        self.assert_rejected(GOOD.replace("    timeout-minutes: 10\n", "    timeout-minutes: 10\n    continue-on-error: true\n"), "key 'continue-on-error'")

    def test_step_if_false_rejected(self):
        self.assert_rejected(GOOD.replace("      - name: Test\n", "      - name: Test\n        if: false\n"), "condition")

    def test_job_if_rejected(self):
        self.assert_rejected(GOOD.replace("    timeout-minutes: 10\n", "    timeout-minutes: 10\n    if: ${{ always() }}\n"), "condition")

    def test_allowlisted_condition_accepted(self):
        text = GOOD.replace("      - name: Test\n", "      - name: Test\n        if: ${{ hashFiles('Cargo.toml') != '' }}\n")
        self.assertEqual(errors_for(text), [])

    def test_custom_shell_template_rejected(self):
        self.assert_rejected(GOOD.replace("        run: |\n", "        shell: bash {0} || true\n        run: |\n"), "shell")

    def test_python_shell_rejected(self):
        self.assert_rejected(GOOD.replace("        run: |\n", "        shell: python\n        run: |\n"), "shell")

    # Normalized-scalar differential cases: these encodings mean the same value
    # to a YAML loader and must get the same verdict.
    def test_quoted_and_plain_false_are_equivalent(self):
        for form in ("false", "'false'", '"false"'):
            with self.subTest(form=form):
                self.assertEqual(errors_for(GOOD.replace("persist-credentials: false", f"persist-credentials: {form}")), [])

    def test_yaml11_boolean_spellings_rejected(self):
        for form in ("no", "False", "off", "FALSE"):
            with self.subTest(form=form):
                self.assert_rejected(GOOD.replace("persist-credentials: false", f"persist-credentials: {form}"), "persist-credentials")

    def test_quoted_and_plain_permission_values_are_equivalent(self):
        for form in ("read", "'read'", '"read"'):
            with self.subTest(form=form):
                self.assertEqual(errors_for(GOOD.replace("contents: read", f"contents: {form}")), [])
        for form in ("write", "'write'", '"write"'):
            with self.subTest(form=form):
                self.assert_rejected(GOOD.replace("contents: read", f"contents: {form}"), "write permission")

    # --- Review round 4: effective (inherited) settings and context normalization ---
    def test_workflow_default_shell_template_rejected(self):
        text = GOOD.replace("jobs:\n", "defaults:\n  run:\n    shell: bash {0} || true\njobs:\n")
        self.assert_rejected(text, "inherited default shell")

    def test_job_default_shell_template_rejected(self):
        text = GOOD.replace("    timeout-minutes: 10\n", "    timeout-minutes: 10\n    defaults:\n      run:\n        shell: pwsh\n")
        self.assert_rejected(text, "inherited default shell")

    def test_default_working_directory_allowed(self):
        text = GOOD.replace("    timeout-minutes: 10\n", "    timeout-minutes: 10\n    defaults:\n      run:\n        working-directory: android\n")
        self.assertEqual(errors_for(text), [])

    def test_unknown_defaults_key_rejected(self):
        text = GOOD.replace("jobs:\n", "defaults:\n  run:\n    shell: bash\n  other:\n    x: y\njobs:\n")
        self.assert_rejected(text, "defaults may only contain")

    def test_shell_behavior_env_rejected_at_every_level(self):
        workflow = GOOD.replace("jobs:\n", "env:\n  BASH_ENV: ./x.sh\njobs:\n")
        job = GOOD.replace("    timeout-minutes: 10\n", "    timeout-minutes: 10\n    env:\n      SHELLOPTS: x\n")
        step = GOOD.replace("        run: |\n", "        env:\n          path: /tmp/fake\n        run: |\n")
        for label, text in (("workflow", workflow), ("job", job), ("step", step)):
            with self.subTest(level=label):
                self.assert_rejected(text, "changes shell/loader behavior")

    def test_ordinary_env_allowed(self):
        text = GOOD.replace("jobs:\n", "env:\n  CARGO_TERM_COLOR: always\njobs:\n")
        self.assertEqual(errors_for(text), [])

    def test_github_env_write_rejected(self):
        self.assert_rejected(GOOD.replace('echo "hello"', 'echo "X=1" >> "$GITHUB_ENV"'), "GITHUB_ENV/GITHUB_PATH")
        self.assert_rejected(GOOD.replace('echo "hello"', 'echo /tmp >> $github_path'), "GITHUB_ENV/GITHUB_PATH")

    def test_secrets_context_case_and_spacing_variants_rejected(self):
        for form in ("${{ SECRETS.PAT }}", "${{ Secrets.PAT }}", "${{ secrets . PAT }}", "${{ toJSON(SECRETS) }}"):
            with self.subTest(form=form):
                text = GOOD.replace("        run: |\n", f"        env:\n          V: {form}\n        run: |\n")
                self.assert_rejected(text, "secrets")

    def test_github_token_case_and_spacing_variants_allowed(self):
        for form in ("${{ secrets.GITHUB_TOKEN }}", "${{ SECRETS.github_token }}", "${{ secrets . GITHUB_TOKEN }}"):
            with self.subTest(form=form):
                text = GOOD.replace("        run: |\n", f"        env:\n          V: {form}\n        run: |\n")
                self.assertEqual(errors_for(text), [])

    def test_github_token_does_not_whitelist_a_second_secret(self):
        text = GOOD.replace("        run: |\n", "        env:\n          V: ${{ SECRETS.GITHUB_TOKEN }}${{ Secrets.PAT }}\n        run: |\n")
        self.assert_rejected(text, "secrets")

    def test_condition_normalization_variants_rejected(self):
        # Equivalent-looking spellings are not normalized; only exact reviewed forms pass.
        for form in ("hashFiles('Cargo.toml') != ''", "${{hashFiles('Cargo.toml') != ''}}", "${{ HASHFILES('Cargo.toml') != '' }}"):
            with self.subTest(form=form):
                text = GOOD.replace("      - name: Test\n", f"      - name: Test\n        if: {form}\n")
                self.assert_rejected(text, "condition")

    def test_untrusted_context_case_variant_in_run_rejected(self):
        self.assert_rejected(GOOD.replace('echo "hello"', 'echo "${{ GITHUB.HEAD_REF }}"'), "run script")

    def test_local_action_allowed(self):
        text = GOOD.replace(f"      - uses: {PIN} # v4.2.2\n        with:\n          persist-credentials: false\n",
                            f"      - uses: {PIN} # v4.2.2\n        with:\n          persist-credentials: false\n"
                            "      - uses: ./.github/actions/local\n")
        self.assertEqual(errors_for(text), [])


if __name__ == "__main__":
    unittest.main()
