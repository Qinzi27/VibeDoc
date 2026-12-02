"""Exercise portable preflight gates against useful edits and adversarial input.
验证可迁移执行前校验器能接受有效修改，并拒绝对抗性输入。
"""

import copy
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from experiments.preflight_lab.gate import ConstraintGate, GateError


# Every editable or locked fixture block has one complete top-level function.
# 每个可编辑或锁定的测试块都包含一个完整的顶层函数。
SOURCE = (
    '# 中文：编辑范围之外的说明。\n'
    '# English: A note outside the editable range.\n'
    '# @AI:CONSTRAINT rules\n'
    '# FORBID_IMPORT: requests, torch\n'
    '# @AI:END\n'
    '\n'
    '# @AI:LOCK fixed\n'
    'def fixed(value):\n'
    '    """保持原值。 / Preserve the original value."""\n'
    '    return value\n'
    '# @AI:END\n'
    '\n'
    '# @AI:EDIT target\n'
    'def target(value):\n'
    '    """将输入加一。 / Add one to the input."""\n'
    '    return value + 1\n'
    '# @AI:END\n'
    '\n'
    'TAIL = "中文尾部 / Chinese tail"\n'
)


class PreflightGateTests(unittest.TestCase):
    """Use isolated workspaces so rejection can also be checked for zero writes.
    使用独立工作区，同时验证拒绝操作不会写入文件。
    """

    def setUp(self):
        """Create a fresh UTF-8 source file and a gate for each test.
        为每项测试创建新的 UTF-8 源文件和校验器。
        """
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.workspace = Path(self.directory.name)
        self.path = self.workspace / 'sample.py'
        self.path.write_bytes(SOURCE.encode('utf-8'))
        self.gate = ConstraintGate(self.workspace)

    def prepare(self, block_id='target'):
        """Prepare the selected explicit block for a small arithmetic change.
        为所选显式块准备一次小型算术修改。
        """
        return self.gate.prepare('sample.py', block_id, task='将加一改为加二 / Change plus one to plus two')

    def replacement(self, package):
        """Change behavior and its bilingual docstring together in the supplied source.
        同时修改所提供源码的行为及对应中英文文档字符串。
        """
        return (
            package['target']['source']
            .replace('return value + 1', 'return value + 2')
            .replace('将输入加一。 / Add one to the input.', '将输入加二。 / Add two to the input.')
        )

    def envelope(self, package=None, replacement=None, proposal_overrides=None):
        """Run a deterministic fake adapter through the actual dispatch boundary.
        通过实际调度边界运行确定性的模拟适配器。
        """
        package = self.prepare() if package is None else package
        proposal = {
            'block_id': package['target']['id'],
            'revision': package['document']['revision'],
            'replacement': self.replacement(package) if replacement is None else replacement,
        }
        proposal.update(proposal_overrides or {})

        def adapter(messages):
            """Return only a proposal while ensuring the host supplied context.
            只返回修改提案，同时确认宿主提供了上下文。
            """
            self.assertTrue(messages)
            return copy.deepcopy(proposal)

        return self.gate.dispatch(package['task_id'], adapter)

    def assertRejected(self, envelope, expected_code=None):
        """Require diagnostics, optionally match a code, and verify zero file writes.
        要求错误诊断、按需核对错误码，并验证没有文件写入。
        """
        before = self.path.read_bytes()
        for operation in (self.gate.validate, self.gate.apply):
            report = operation(envelope)
            self.assertFalse(report['ok'], report)
            self.assertTrue(report['violations'], report)
            for violation in report['violations']:
                self.assertTrue(violation['code'])
                self.assertTrue(violation['message'])
            if expected_code is not None:
                self.assertIn(expected_code, {item['code'] for item in report['violations']})
            self.assertIn('diff', report)
            self.assertEqual(self.path.read_bytes(), before)

    def assertPrepareRejected(self, path='sample.py', block_id='target'):
        """Require malformed documents or forbidden targets to fail before dispatch.
        要求格式错误的文档或禁止的目标在调度之前失败。
        """
        before = self.path.read_bytes()
        with self.assertRaises(GateError) as error:
            self.gate.prepare(path, block_id)
        self.assertTrue(error.exception.code)
        self.assertTrue(error.exception.message)
        self.assertEqual(self.path.read_bytes(), before)

    def test_valid_patch_completes_full_cycle(self):
        """A legitimate task receives context, previews a diff, and applies one change.
        合法任务获得上下文、预览差异，并应用一次修改。
        """
        package = self.prepare()
        self.assertEqual(package['target']['id'], 'target')
        self.assertTrue(package['document']['path'])
        self.assertTrue(package['document']['revision'])
        messages = self.gate.messages(package['task_id'])
        self.assertIn('FORBID_IMPORT', str(messages))
        self.assertIn('requests', str(messages))
        envelope = self.envelope(package)
        report = self.gate.validate(envelope)
        self.assertTrue(report['ok'], report)
        self.assertFalse(report['violations'])
        self.assertIn('return value + 2', report['diff'])
        self.assertEqual(self.path.read_bytes(), SOURCE.encode('utf-8'))
        applied = self.gate.apply(envelope)
        self.assertTrue(applied['ok'], applied)
        self.assertIn(b'return value + 2', self.path.read_bytes())
        self.assertNotIn(b'return value + 1', self.path.read_bytes())

    def test_missing_messages_are_rejected_before_adapter_runs(self):
        """An empty context cannot produce a trusted execution receipt.
        空上下文不能生成可信执行回执。
        """
        package = self.prepare()
        calls = []
        with self.assertRaises(GateError):
            self.gate.dispatch(package['task_id'], lambda messages: calls.append(messages), messages=[])
        self.assertEqual(calls, [])

    def test_modified_constraint_messages_are_rejected_before_adapter_runs(self):
        """Removing a declared constraint from messages must stop dispatch.
        从消息中删去已声明的约束必须阻止调度。
        """
        package = self.prepare()
        messages = copy.deepcopy(self.gate.messages(package['task_id']))
        changed = False
        for message in messages:
            if 'requests' in message.get('content', ''):
                message['content'] = message['content'].replace('requests', 'allowed_library')
                changed = True
        self.assertTrue(changed)
        calls = []
        with self.assertRaises(GateError):
            self.gate.dispatch(package['task_id'], lambda context: calls.append(context), messages=messages)
        self.assertEqual(calls, [])

    def test_unissued_proposal_has_no_trusted_receipt(self):
        """A model-authored proposal alone cannot authorize a write.
        仅由模型编写的提案不能授权写入。
        """
        package = self.prepare()
        self.assertRejected({
            'task_id': package['task_id'],
            'proposal': {
                'block_id': 'target',
                'revision': package['document']['revision'],
                'replacement': self.replacement(package),
            },
        })

    def test_receipt_cannot_move_to_another_task(self):
        """A receipt issued for one task cannot be reused for a second task.
        为一个任务签发的回执不能用于另一个任务。
        """
        first = self.prepare()
        envelope = self.envelope(first)
        second = self.prepare()
        envelope['task_id'] = second['task_id']
        self.assertRejected(envelope)

    def test_changing_proposal_after_dispatch_invalidates_receipt(self):
        """A trusted response cannot be replaced after its receipt is issued.
        签发回执之后不能替换已记录的响应。
        """
        envelope = self.envelope()
        envelope['proposal']['replacement'] = envelope['proposal']['replacement'].replace('value + 2', 'value + 99')
        self.assertRejected(envelope)

    def test_external_file_change_is_preserved(self):
        """A stale proposal cannot overwrite newer external changes.
        过期提案不能覆盖较新的外部修改。
        """
        envelope = self.envelope()
        external = SOURCE.replace('TAIL =', 'EXTERNAL_TAIL =').encode('utf-8')
        self.path.write_bytes(external)
        self.assertRejected(envelope)
        self.assertEqual(self.path.read_bytes(), external)

    def test_locked_block_cannot_be_prepared_for_edit(self):
        """LOCK blocks are never authorized as edit targets.
        LOCK 块永远不能作为已授权编辑目标。
        """
        self.assertPrepareRejected(block_id='fixed')

    def test_replacement_cannot_inject_protocol_boundaries(self):
        """A replacement cannot close its scope and declare another editable block.
        替换内容不能结束自身范围并声明另一个可编辑块。
        """
        package = self.prepare()
        replacement = self.replacement(package) + '\n# @AI:END\n# @AI:EDIT injected\ndef injected():\n    return 0\n'
        self.assertRejected(self.envelope(package, replacement))

    def test_replacement_cannot_add_a_second_top_level_function(self):
        """Single-block editing cannot smuggle in an additional module-level function.
        单块编辑不能夹带额外的模块级函数。
        """
        package = self.prepare()
        replacement = self.replacement(package) + '\ndef injected():\n    return 0\n'
        self.assertRejected(self.envelope(package, replacement))

    def test_public_signature_cannot_change(self):
        """An implementation edit cannot silently change the callable interface.
        实现修改不能静默改变可调用接口。
        """
        package = self.prepare()
        replacement = self.replacement(package).replace('def target(value):', 'def target(value, extra=0):')
        self.assertRejected(self.envelope(package, replacement))

    def test_forbidden_static_imports_are_rejected(self):
        """Both import syntax forms must respect forbidden module roots.
        两种导入语法都必须遵守禁止模块根名称的规则。
        """
        for statement in ('import requests', 'import requests.sessions as session', 'from torch import Tensor'):
            with self.subTest(statement=statement):
                package = self.prepare()
                replacement = self.replacement(package).replace('    return value + 2', '    ' + statement + '\n    return value + 2')
                self.assertRejected(self.envelope(package, replacement))

    def test_unknown_natural_language_rule_fails_closed(self):
        """Unsupported natural-language rules cannot silently count as verified.
        不支持的自然语言约束不能静默视为验证通过。
        """
        source = SOURCE.replace('# FORBID_IMPORT: requests, torch', '# 保持实现简洁。 / Keep the implementation simple.')
        self.path.write_bytes(source.encode('utf-8'))
        try:
            package = self.prepare()
        except GateError:
            return
        self.assertRejected(self.envelope(package))

    def test_markers_inside_strings_do_not_declare_permissions(self):
        """A string containing fake tags neither grants access nor breaks real blocks.
        字符串中的伪标签既不能授予权限，也不应破坏真实块。
        """
        prefix = 'EXAMPLE = """\n# @AI:EDIT phantom\ndef phantom():\n    return 0\n# @AI:END\n"""\n'
        self.path.write_bytes((prefix + SOURCE).encode('utf-8'))
        self.assertPrepareRejected(block_id='phantom')
        report = self.gate.validate(self.envelope())
        self.assertTrue(report['ok'], report)

    def test_missing_explicit_end_is_rejected(self):
        """An unclosed final block has no trustworthy writable boundary.
        未闭合的末尾块没有可信的可写边界。
        """
        self.path.write_bytes(SOURCE.rsplit('# @AI:END', 1)[0].encode('utf-8'))
        self.assertPrepareRejected()

    def test_nested_blocks_are_rejected(self):
        """Nested permission markers cannot redefine the containing scope.
        嵌套权限标签不能重新定义外层作用域。
        """
        source = SOURCE.replace('# @AI:EDIT target\n', '# @AI:EDIT target\n# @AI:LOCK nested\n')
        self.path.write_bytes(source.encode('utf-8'))
        self.assertPrepareRejected()

    def test_duplicate_block_ids_are_rejected(self):
        """Repeated IDs cannot ambiguously select a different function.
        重复 ID 不能模糊地选中另一个函数。
        """
        self.path.write_bytes(SOURCE.replace('# @AI:LOCK fixed', '# @AI:LOCK target').encode('utf-8'))
        self.assertPrepareRejected()

    def test_crlf_unicode_and_no_final_newline_are_preserved(self):
        """Applying one block preserves every other original byte, including line endings.
        应用单块修改保留其余所有原始字节，包括换行形式。
        """
        original = SOURCE.rstrip('\n').replace('\n', '\r\n').encode('utf-8')
        self.path.write_bytes(original)
        report = self.gate.apply(self.envelope())
        self.assertTrue(report['ok'], report)
        expected = (
            original.replace(b'return value + 1', b'return value + 2')
            .replace('将输入加一。 / Add one to the input.'.encode('utf-8'), '将输入加二。 / Add two to the input.'.encode('utf-8'))
        )
        self.assertEqual(self.path.read_bytes(), expected)
        self.assertFalse(self.path.read_bytes().endswith(b'\n'))

    def test_applied_receipt_cannot_be_replayed(self):
        """A successful write consumes its one-use authorization.
        成功写入会消耗其一次性授权。
        """
        envelope = self.envelope()
        first = self.gate.apply(envelope)
        self.assertTrue(first['ok'], first)
        self.assertRejected(envelope)

    def test_parent_directory_escape_is_rejected(self):
        """Relative parent traversal cannot read a file outside the workspace.
        相对父目录跳转不能读取工作区之外的文件。
        """
        with tempfile.TemporaryDirectory(dir=str(self.workspace.parent)) as outside_dir:
            outside = Path(outside_dir) / 'outside.py'
            outside.write_bytes(SOURCE.encode('utf-8'))
            self.assertPrepareRejected(path='../' + Path(outside_dir).name + '/outside.py')
            self.assertEqual(outside.read_bytes(), SOURCE.encode('utf-8'))

    def test_symlink_escape_is_rejected(self):
        """A workspace symlink cannot authorize editing an external file.
        工作区内的符号链接不能授权编辑外部文件。
        """
        with tempfile.TemporaryDirectory() as outside_directory:
            outside = Path(outside_directory) / 'outside.py'
            outside.write_bytes(SOURCE.encode('utf-8'))
            link = self.workspace / 'linked.py'
            try:
                link.symlink_to(outside)
            except (OSError, NotImplementedError) as error:
                self.skipTest('Symlinks unavailable / 符号链接不可用: {}'.format(error))
            self.assertPrepareRejected(path='linked.py')
            self.assertEqual(outside.read_bytes(), SOURCE.encode('utf-8'))

    def test_adapter_cannot_change_target_or_revision(self):
        """An adapter response must retain the task's target and original revision.
        适配器响应必须保留任务目标及原始版本。
        """
        for overrides in ({'block_id': 'fixed'}, {'revision': 'not-the-original-revision'}):
            with self.subTest(overrides=overrides):
                package = self.prepare()
                self.assertRejected(self.envelope(package, proposal_overrides=overrides))

    def test_ast_parseable_but_uncompilable_replacements_are_rejected(self):
        """AST parsing alone must not admit invalid control flow or scope bindings.
        不能仅凭 AST 解析成功就放行无效控制流或作用域绑定。
        """
        for statement in ('break', 'await value', 'nonlocal missing'):
            with self.subTest(statement=statement):
                package = self.prepare()
                replacement = self.replacement(package).replace('    return value + 2', '    ' + statement)
                self.assertRejected(self.envelope(package, replacement))

    def test_unpaired_surrogate_is_a_structured_dispatch_error(self):
        """A JSON-representable surrogate is rejected before hashing or writing source.
        可用 JSON 表示的孤立代理码位必须在哈希或写入源码前被拒绝。
        """
        package = self.prepare()
        replacement = self.replacement(package) + '# ' + chr(0xD800) + '\n'
        before = self.path.read_bytes()
        with self.assertRaises(GateError) as error:
            self.envelope(package, replacement)
        self.assertEqual(error.exception.code, 'invalid_proposal')
        self.assertTrue(error.exception.message)
        self.assertEqual(self.path.read_bytes(), before)

    def test_from_import_cannot_bypass_a_forbidden_submodule(self):
        """Importing a named member must also check its qualified module path.
        导入具名成员时也必须检查其完整模块路径。
        """
        source = SOURCE.replace('FORBID_IMPORT: requests, torch', 'FORBID_IMPORT: torch.nn')
        self.path.write_bytes(source.encode('utf-8'))
        package = self.prepare()
        replacement = self.replacement(package).replace('    return value + 2', '    from torch import nn\n    return value + 2')
        self.assertRejected(self.envelope(package, replacement), expected_code='forbidden_import')

    def test_star_import_cannot_hide_a_forbidden_submodule(self):
        """A module-level wildcard import cannot silently include a forbidden member.
        模块级通配导入不能静默包含被禁止的成员。
        """
        source = 'from torch import *\n' + SOURCE.replace('FORBID_IMPORT: requests, torch', 'FORBID_IMPORT: torch.nn')
        self.path.write_bytes(source.encode('utf-8'))
        self.assertRejected(self.envelope(), expected_code='unverified_import')

    def test_unresolved_relative_import_fails_closed_when_rules_exist(self):
        """Relative imports need verified resolution before import rules can pass.
        相对导入必须经过可验证的解析，导入约束才能通过。
        """
        for statement in ('from . import sibling', 'from .torch import nn'):
            with self.subTest(statement=statement):
                package = self.prepare()
                replacement = self.replacement(package).replace('    return value + 2', '    ' + statement + '\n    return value + 2')
                self.assertRejected(self.envelope(package, replacement), expected_code='unverified_import')

    def test_lock_cleanup_failure_preserves_successful_commit_status(self):
        """A leftover lock warns the caller without hiding an already committed edit.
        遗留锁应向调用方发出警告，不能掩盖已经提交的修改。
        """
        envelope = self.envelope()
        lock_path = self.path.resolve().with_name(self.path.name + '.vibedoc-preflight.lock')
        original_unlink = Path.unlink

        def fail_lock_unlink(path, *args, **kwargs):
            """Fail cleanup only for this test's exact lock path.
            仅使本测试的精确锁路径清理失败。
            """
            if path == lock_path:
                raise PermissionError('Injected lock cleanup failure / 注入锁清理故障')
            return original_unlink(path, *args, **kwargs)

        try:
            with mock.patch.object(Path, 'unlink', new=fail_lock_unlink):
                report = self.gate.apply(envelope)
            self.assertTrue(report['ok'], report)
            self.assertTrue(report['applied'], report)
            self.assertFalse(report['violations'])
            self.assertTrue(report['cleanup_warnings'], report)
            self.assertIn('lock_cleanup_failed', {item['code'] for item in report['cleanup_warnings']})
            self.assertIn(b'return value + 2', self.path.read_bytes())
            self.assertNotIn(b'return value + 1', self.path.read_bytes())
        finally:
            original_unlink(lock_path, missing_ok=True)

    def test_temporary_cleanup_failure_preserves_failed_commit_status(self):
        """Failed replacement and cleanup keep source unchanged and report both failures.
        替换与清理都失败时，源码保持不变，并报告两项故障。
        """
        envelope = self.envelope()
        before = self.path.read_bytes()
        original_unlink = Path.unlink
        original_replace = os.replace
        leftovers = []
        canonical_workspace = self.workspace.resolve()
        canonical_source = self.path.resolve()

        def is_own_temporary(path):
            """Match only gate-created temporary files in this test's workspace.
            只匹配本测试工作区内由校验器创建的临时文件。
            """
            path = Path(path)
            return path.parent.resolve() == canonical_workspace and path.name.startswith('.vibedoc-preflight-') and path.suffix == '.tmp'

        def fail_replace(source, destination, *args, **kwargs):
            """Fail only the attempted replacement of this test's source file.
            仅使替换本测试源文件的尝试失败。
            """
            if is_own_temporary(source) and Path(destination).resolve() == canonical_source:
                raise OSError('Injected replacement failure / 注入替换故障')
            return original_replace(source, destination, *args, **kwargs)

        def fail_temporary_unlink(path, *args, **kwargs):
            """Retain the exact temporary file for explicit cleanup after the mock ends.
            保留精确匹配的临时文件，在模拟结束后显式清理。
            """
            if is_own_temporary(path):
                leftovers.append(path)
                raise PermissionError('Injected temporary cleanup failure / 注入临时文件清理故障')
            return original_unlink(path, *args, **kwargs)

        try:
            with mock.patch('experiments.preflight_lab.gate.os.replace', new=fail_replace):
                with mock.patch.object(Path, 'unlink', new=fail_temporary_unlink):
                    report = self.gate.apply(envelope)
            self.assertFalse(report['ok'], report)
            self.assertFalse(report['applied'], report)
            self.assertIn('write_failed', {item['code'] for item in report['violations']})
            self.assertTrue(report['cleanup_warnings'], report)
            self.assertIn('temporary_cleanup_failed', {item['code'] for item in report['cleanup_warnings']})
            self.assertTrue(leftovers)
            self.assertEqual(self.path.read_bytes(), before)
        finally:
            for path in leftovers:
                original_unlink(path, missing_ok=True)


if __name__ == '__main__':
    unittest.main()
