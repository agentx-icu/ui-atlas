import tempfile
import unittest
from pathlib import Path

from test_contract import png
from ui_atlas import source
from ui_atlas.cli import finalize
from ui_atlas.model import image_path, normalized_jobs, read_json, sha_file, write_json
from ui_atlas.render import publish, render, rendered_manifest_sha256


class SourceSnapshotTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.adapter = self.root / "adapter"
        self.adapter.mkdir()
        source.git(self.repo, "init", "-b", "main")
        (self.repo / "tracked").write_text("sample")
        source.git(self.repo, "add", ".")
        source.git(self.repo, "-c", "user.name=Sample", "-c", "user.email=test@example.invalid",
                   "commit", "-m", "Initial")

    def lock(self, *input_paths):
        return source.lock_source(self.repo, "worktree", self.adapter, input_paths)

    def test_external_symlink_cannot_be_a_worktree_input(self):
        external = self.root / "outside.txt"
        external.write_text("changed independently")
        (self.repo / "input.txt").symlink_to(external)
        with self.assertRaisesRegex(ValueError, "符号链接.*越出"):
            self.lock()

    def test_committed_external_symlink_cannot_enter_an_offline_checkout(self):
        (self.repo / "input.txt").symlink_to(self.root / "outside.txt")
        source.git(self.repo, "add", "input.txt")
        source.git(self.repo, "-c", "user.name=Sample", "-c", "user.email=test@example.invalid",
                   "commit", "-m", "Unsafe link")
        record = dict(mode="offline", commit=source.git(self.repo, "rev-parse", "HEAD"), dependency_files={})
        with self.assertRaisesRegex(ValueError, "符号链接.*越出"):
            source.isolated_checkout(self.repo, self.root / "checkout", record, None)


    def test_staged_deletion_remains_deleted_in_frozen_checkout(self):
        source.git(self.repo, 'rm', 'tracked')
        record, inputs = self.lock()
        checkout = self.root / 'checkout'
        source.isolated_checkout(self.repo, checkout, record, inputs)
        self.assertFalse((checkout / 'tracked').exists())

    def test_generated_output_inside_worktree_is_not_a_build_input(self):
        output = self.repo / 'ui-atlas-output'
        artifact = output / 'runs' / 'current' / 'manifest.json'
        write_json(artifact, {'state': 'plan'})
        record, inputs = source.lock_source(self.repo, 'worktree', self.adapter, output=output)
        write_json(artifact, {'state': 'now capturing'})
        checkout = self.root / 'checkout'
        source.isolated_checkout(self.repo, checkout, record, inputs)
        self.assertEqual(record['fingerprint'], source.lock_source(
            self.repo, 'worktree', self.adapter, output=output)[0]['fingerprint'])
        self.assertFalse((checkout / output.name).exists())
        self.assertEqual((checkout / 'tracked').read_text(), 'sample')

    def test_worktree_output_cannot_hide_tracked_build_files(self):
        output = self.repo / 'project-assets'
        output.mkdir()
        (output / 'asset.txt').write_text('working input')
        source.git(self.repo, 'add', '.')
        with self.assertRaisesRegex(ValueError, '输出目录.*跟踪'):
            source.lock_source(self.repo, 'worktree', self.adapter, output=output)

    def test_worktree_output_cannot_supply_a_linked_build_input(self):
        output = self.repo / 'ui-atlas-output'
        output.mkdir()
        asset = output / 'asset.txt'
        asset.write_text('changes independently during a run')
        (self.repo / 'linked-input').symlink_to(asset.relative_to(self.repo))
        with self.assertRaisesRegex(ValueError, '链接指向图册输出目录'):
            source.lock_source(self.repo, 'worktree', self.adapter, output=output)

    def test_worktree_freezes_a_file_explicitly_referenced_by_a_link(self):
        (self.repo / '.gitignore').write_text('local-input\nintermediate\n')
        asset = self.repo / 'local-input'
        asset.write_text('working input')
        (self.repo / 'intermediate').symlink_to(asset.name)
        (self.repo / 'linked-input').symlink_to('intermediate')
        record, inputs = self.lock()
        checkout = self.root / 'checkout'
        source.isolated_checkout(self.repo, checkout, record, inputs)
        self.assertEqual((checkout / 'linked-input').read_text(), 'working input')
        asset.write_text('changed after capture')
        self.assertNotEqual(self.lock()[0]['fingerprint'], record['fingerprint'])

    def test_directory_replaced_by_untracked_file_is_frozen(self):
        package = self.repo / 'root-module'
        package.mkdir()
        child = package / 'old'
        child.write_text('old')
        source.git(self.repo, 'add', '.')
        source.git(self.repo, '-c', 'user.name=Sample', '-c', 'user.email=test@example.invalid',
                   'commit', '-m', 'Track directory')
        child.unlink()
        package.rmdir()
        package.write_text('replacement')
        record, inputs = self.lock()
        checkout = self.root / 'checkout'
        source.isolated_checkout(self.repo, checkout, record, inputs)
        self.assertEqual((checkout / package.name).read_text(), 'replacement')

    def test_directory_replaced_by_internal_symlink_preserves_the_link(self):
        original = self.repo / 'lib'
        original.mkdir()
        (original / 'widget.dart').write_text('original')
        identity = ('-c', 'user.name=Sample', '-c', 'user.email=test@example.invalid')
        source.git(self.repo, 'add', '.')
        source.git(self.repo, *identity, 'commit', '-m', 'Track the original directory')
        source.git(self.repo, 'mv', 'lib', 'src')
        (self.repo / 'src/widget.dart').write_text('worktree change')
        (self.repo / '.gitignore').write_text('lib\n')
        original.symlink_to('src', target_is_directory=True)
        self.assertNotIn('lib', source.git_files(self.repo))

        record, inputs = self.lock()
        checkout = self.root / 'checkout'
        source.isolated_checkout(self.repo, checkout, record, inputs)
        self.assertTrue((checkout / 'lib').is_symlink())
        self.assertEqual((checkout / 'lib/widget.dart').read_text(), 'worktree change')
        self.assertEqual((checkout / 'lib').resolve(), checkout / 'src')

    def test_ignored_external_link_cannot_replace_a_tracked_directory(self):
        from shutil import rmtree

        directory = self.repo / 'lib'
        directory.mkdir()
        (directory / 'widget.dart').write_text('tracked')
        source.git(self.repo, 'add', '.')
        source.git(self.repo, '-c', 'user.name=Sample', '-c', 'user.email=test@example.invalid',
                   'commit', '-m', 'Track directory')
        outside = self.root / 'outside'
        outside.mkdir()
        rmtree(directory)
        (self.repo / '.gitignore').write_text('lib\n')
        directory.symlink_to(outside, target_is_directory=True)
        self.assertNotIn('lib', source.git_files(self.repo))
        with self.assertRaisesRegex(ValueError, '符号链接.*越出'):
            self.lock()

    def test_replacement_link_freezes_tracked_files_at_ignored_target(self):
        directory = self.repo / 'lib'
        directory.mkdir()
        (directory / 'widget.dart').write_text('tracked')
        source.git(self.repo, 'add', '.')
        source.git(self.repo, '-c', 'user.name=Sample', '-c', 'user.email=test@example.invalid',
                   'commit', '-m', 'Track directory')
        generated = self.repo / '.generated'
        generated.mkdir()
        target = generated / 'renamed-native'
        directory.rename(target)
        (target / 'widget.dart').write_text('current source')
        (target / 'helper.dart').write_text('new source')
        (target / 'build').mkdir()
        (target / 'build/cache').write_text('generated artifact')
        (target / 'Podfile').touch()
        cache = self.root / 'pub-cache'
        cache.mkdir()
        for artifact in ('.symlinks/plugins', 'Flutter/ephemeral'):
            generated_plugins = target / artifact
            generated_plugins.mkdir(parents=True)
            (generated_plugins / 'plugin').symlink_to(cache, target_is_directory=True)
        (self.repo / '.gitignore').write_text('lib\n.generated\n')
        directory.symlink_to('.generated/renamed-native', target_is_directory=True)

        record, inputs = self.lock()
        checkout = self.root / 'checkout'
        source.isolated_checkout(self.repo, checkout, record, inputs)
        self.assertTrue((checkout / 'lib').is_symlink())
        self.assertEqual((checkout / 'lib/widget.dart').read_text(), 'current source')
        self.assertEqual((checkout / 'lib/helper.dart').read_text(), 'new source')
        self.assertFalse((checkout / 'lib/build').exists())
        self.assertFalse((checkout / 'lib/.symlinks').exists())
        self.assertFalse((checkout / 'lib/Flutter/ephemeral').exists())

    def test_replacement_link_respects_git_ignore_in_an_already_listed_target(self):
        original = self.repo / 'original'
        target = self.repo / 'native'
        for path in (original, target):
            path.mkdir()
            (path / 'source.txt').write_text(path.name)
        (self.repo / '.gitignore').write_text('native/local-cache\n')
        source.git(self.repo, 'add', '.')
        source.git(self.repo, '-c', 'user.name=Sample', '-c', 'user.email=test@example.invalid',
                   'commit', '-m', 'Track both directories')
        (original / 'source.txt').unlink()
        original.rmdir()
        original.symlink_to('native', target_is_directory=True)
        (target / 'local-cache').symlink_to(self.root, target_is_directory=True)

        record, inputs = self.lock()
        checkout = self.root / 'checkout'
        source.isolated_checkout(self.repo, checkout, record, inputs)
        self.assertEqual((checkout / 'original/source.txt').read_text(), 'native')
        self.assertFalse((checkout / 'native/local-cache').is_symlink())

    def test_offline_checkout_uses_locally_cached_submodule_commit(self):
        from shutil import rmtree

        upstream = self.root / 'native-upstream'
        upstream.mkdir()
        source.git(upstream, 'init', '-b', 'main')
        (upstream / 'native.txt').write_text('cached pinned content')
        source.git(upstream, 'add', '.')
        source.git(upstream, '-c', 'user.name=Sample', '-c', 'user.email=test@example.invalid',
                   'commit', '-m', 'Native dependency')
        submodule = 'native module'
        source.git(self.repo, '-c', 'protocol.file.allow=always', 'submodule', 'add', '--',
                   str(upstream), submodule)
        source.git(self.repo, 'add', '.')
        source.git(self.repo, '-c', 'user.name=Sample', '-c', 'user.email=test@example.invalid',
                   'commit', '-m', 'Pin native dependency')
        pin = source.git(self.repo / submodule, 'rev-parse', 'HEAD')
        (self.repo / submodule / 'native.txt').write_text('dirty local checkout')
        rmtree(upstream)
        record = {'mode': 'offline', 'commit': source.git(self.repo, 'rev-parse', 'HEAD')}
        checkout = self.root / 'checkout'
        submodules = source.isolated_checkout(self.repo, checkout, record, None)
        self.assertEqual((checkout / submodule / 'native.txt').read_text(), 'cached pinned content')
        self.assertEqual(source.git(checkout / submodule, 'rev-parse', 'HEAD'), pin)
        self.assertTrue(any(line.lstrip().startswith(pin) for line in submodules))
        self.assertEqual((self.repo / submodule / 'native.txt').read_text(), 'dirty local checkout')

    def test_worktree_submodule_replaces_files_from_previous_gitlink(self):
        from shutil import rmtree
        from unittest.mock import patch

        upstream = self.root / 'module-upstream'
        upstream.mkdir()
        identity = ('-c', 'user.name=Sample', '-c', 'user.email=test@example.invalid')
        source.git(upstream, 'init', '-b', 'main')
        (upstream / 'old-only').write_text('original pin')
        source.git(upstream, 'add', '.')
        source.git(upstream, *identity, 'commit', '-m', 'Pin A')
        source.git(self.repo, '-c', 'protocol.file.allow=always', 'submodule', 'add', '--', str(upstream), 'module')
        source.git(self.repo, *identity, 'commit', '-am', 'Pin dependency A')
        source.git(upstream, 'rm', 'old-only')
        (upstream / 'new-only').write_text('new pin')
        source.git(upstream, 'add', '.')
        source.git(upstream, *identity, 'commit', '-m', 'Pin B')
        pin = source.git(upstream, 'rev-parse', 'HEAD')
        source.git(self.repo / 'module', 'fetch', '--no-tags', 'origin', pin)
        source.git(self.repo / 'module', 'checkout', '--detach', pin)
        (self.repo / 'module' / 'new-only').write_text('new pin and draft')
        rmtree(upstream)
        record, inputs = self.lock()
        checkout = self.root / 'checkout'
        with patch.dict(source.GIT_ENV, {'GIT_ALLOW_PROTOCOL': 'file'}):
            source.isolated_checkout(self.repo, checkout, record, inputs)
            # The built-in adapters bootstrap their dependencies using this command.
            source.git(checkout, 'submodule', 'update', '--init', '--recursive')
        self.assertEqual(source.git(checkout / 'module', 'rev-parse', 'HEAD'), pin)
        self.assertFalse((checkout / 'module' / 'old-only').exists())
        self.assertEqual((checkout / 'module' / 'new-only').read_text(), 'new pin and draft')

    def test_worktree_resolves_relative_submodule_urls_against_upstream(self):
        from unittest.mock import patch

        upstream = self.root / 'upstream'
        child, parent = upstream / 'child.git', upstream / 'parent.git'
        identity = ('-c', 'user.name=Sample', '-c', 'user.email=test@example.invalid')
        for repo in (child, parent):
            repo.mkdir(parents=True)
            source.git(repo, 'init', '-b', 'main')
        (child / 'native.txt').write_text('nested pin')
        source.git(child, 'add', '.')
        source.git(child, *identity, 'commit', '-m', 'Nested dependency')
        source.git(parent, '-c', 'protocol.file.allow=always', 'submodule', 'add', '--', '../child.git', 'nested')
        source.git(parent, *identity, 'commit', '-am', 'Pin nested dependency')
        source.git(self.repo, 'remote', 'add', 'origin', '../upstream/root.git')
        source.git(self.repo, '-c', 'protocol.file.allow=always', 'submodule', 'add', '--', '../parent.git', 'module')
        source.git(self.repo, *identity, 'commit', '-am', 'Pin parent dependency')

        for state in ('cached', 'uninitialized'):
            with self.subTest(state=state):
                if state == 'uninitialized':
                    source.git(self.repo, 'submodule', 'deinit', '-f', '--', 'module')
                self.assertFalse((self.repo / 'module/nested/.git').exists())
                record, inputs = self.lock()
                checkout = self.root / state
                with patch.dict(source.GIT_ENV, {'GIT_ALLOW_PROTOCOL': 'file'}):
                    source.isolated_checkout(self.repo, checkout, record, inputs)
                self.assertEqual((checkout / 'module/nested/native.txt').read_text(), 'nested pin')

    def test_inline_yaml_path_dependency_is_frozen_and_rewritten(self):
        package = self.root / 'package #1'
        package.mkdir()
        (package / 'pubspec.yaml').write_text('name: package\n')
        asset = package / 'asset.txt'
        asset.write_text('locked')
        (self.repo / 'pubspec.yaml').write_text(
            'dependencies: {"package": {path: "../package #1"}}  # local\n'
            "dependency_overrides:\n  package: {\n    'path': '../package #1'  # override\n  }\n"
        )
        record, inputs = self.lock()
        checkout = self.root / 'checkout'
        source.isolated_checkout(self.repo, checkout, record, inputs)
        frozen = next((self.root / 'path-dependencies').iterdir())
        rendered = (checkout / 'pubspec.yaml').read_text()
        self.assertIn('{path: ../path-dependencies/', rendered)
        self.assertIn("'path': ../path-dependencies/", rendered)
        self.assertIn('  # override\n  }', rendered)
        asset.write_text('changed after freezing')
        self.assertEqual((frozen / 'asset.txt').read_text(), 'locked')
        self.assertNotEqual(self.lock()[0]['fingerprint'], record['fingerprint'])

    def test_unquoted_path_retains_hash_without_yaml_comment_whitespace(self):
        package = self.root / 'example#variant'
        package.mkdir()
        (package / 'pubspec.yaml').write_text('name: example\n')
        (self.repo / 'pubspec.yaml').write_text(
            'dependencies:\n  example:\n    path : ../example#variant  # block\n'
            'dependency_overrides: {example: {path : ../example#variant}}  # flow\n'
        )
        record, inputs = self.lock()
        checkout = self.root / 'checkout'
        source.isolated_checkout(self.repo, checkout, record, inputs)
        rendered = (checkout / 'pubspec.yaml').read_text()
        self.assertEqual(rendered.count('path : ../path-dependencies/'), 2)
        self.assertIn('  # block\n', rendered)
        self.assertIn('  # flow\n', rendered)

    def test_yaml_path_alias_rewrites_only_the_dependency_use(self):
        package = self.root / 'shared'
        package.mkdir()
        (package / 'pubspec.yaml').write_text('name: shared\n')
        asset = package / 'source.txt'
        asset.write_text('locked')
        (self.repo / 'pubspec.yaml').write_text(
            f"shared_path: &shared '{package}'\n"
            'other: *shared\n'
            'dependencies: {shared: {path: *shared}}\n'
        )
        record, inputs = self.lock()
        checkout = self.root / 'checkout'
        source.isolated_checkout(self.repo, checkout, record, inputs)
        rendered = (checkout / 'pubspec.yaml').read_text()
        self.assertIn(f"shared_path: &shared '{package}'\nother: *shared\n", rendered)
        self.assertIn('{path: ../path-dependencies/', rendered)
        frozen = next((self.root / 'path-dependencies').iterdir())
        asset.write_text('changed')
        self.assertEqual((frozen / 'source.txt').read_text(), 'locked')
        self.assertNotEqual(self.lock()[0]['fingerprint'], record['fingerprint'])

    def test_folded_pubspec_path_preserves_the_following_key(self):
        package = self.root / 'shared'
        package.mkdir()
        (package / 'pubspec.yaml').write_text('name: shared\n')
        (self.repo / 'pubspec_overrides.yaml').write_text(
            f'dependency_overrides:\n  shared:\n    path: >-\n      {package}\nnext: kept\n'
        )
        record, inputs = self.lock()
        checkout = self.root / 'checkout'
        source.isolated_checkout(self.repo, checkout, record, inputs)
        rendered = (checkout / 'pubspec_overrides.yaml').read_text()
        self.assertIn('path: ../path-dependencies/', rendered)
        self.assertTrue(rendered.endswith('\nnext: kept\n'))

    def test_submodule_deletion_is_not_restored_from_parent_commit(self):
        from shutil import rmtree

        upstream = self.root / 'old-module'
        upstream.mkdir()
        identity = ('-c', 'user.name=Sample', '-c', 'user.email=test@example.invalid')
        source.git(upstream, 'init', '-b', 'main')
        source.git(upstream, *identity, 'commit', '--allow-empty', '-m', 'Module')
        source.git(self.repo, '-c', 'protocol.file.allow=always', 'submodule', 'add', '--', str(upstream), 'module')
        source.git(self.repo, *identity, 'commit', '-am', 'Pin module')
        rmtree(self.repo / 'module')
        for state in ('unstaged', 'staged'):
            with self.subTest(state=state):
                if state == 'staged':
                    source.git(self.repo, 'rm', '-f', 'module')
                record, inputs = self.lock()
                checkout = self.root / state
                self.assertEqual(source.isolated_checkout(self.repo, checkout, record, inputs), [])
                self.assertFalse((checkout / 'module').exists())

    def test_removed_gitlink_with_untracked_checkout_is_copied_once(self):
        upstream = self.root / 'former-submodule'
        upstream.mkdir()
        identity = ('-c', 'user.name=Sample', '-c', 'user.email=test@example.invalid')
        source.git(upstream, 'init', '-b', 'main')
        (upstream / 'source.txt').write_text('cached content')
        source.git(upstream, 'add', '.')
        source.git(upstream, *identity, 'commit', '-m', 'Module')
        source.git(self.repo, '-c', 'protocol.file.allow=always', 'submodule', 'add', '--', str(upstream), 'module')
        source.git(self.repo, *identity, 'commit', '-am', 'Pin module')
        source.git(self.repo, 'rm', '--cached', 'module')
        (self.repo / 'module/source.txt').write_text('local content')

        record, inputs = self.lock()
        checkout = self.root / 'checkout'
        self.assertEqual(source.isolated_checkout(self.repo, checkout, record, inputs), [])
        self.assertEqual((checkout / 'module/source.txt').read_text(), 'local content')

    def test_committed_internal_absolute_symlink_is_rebased_in_worktree_mode(self):
        link = self.repo / 'tracked-link'
        link.symlink_to(self.repo / 'tracked')
        source.git(self.repo, 'add', 'tracked-link')
        source.git(self.repo, '-c', 'user.name=Sample', '-c', 'user.email=test@example.invalid',
                   'commit', '-m', 'Track link')
        record, inputs = self.lock()
        checkout = self.root / 'checkout'
        source.isolated_checkout(self.repo, checkout, record, inputs)
        self.assertEqual((checkout / link.name).resolve(), checkout / 'tracked')

    def test_internal_absolute_symlink_is_rebased_to_the_frozen_checkout(self):
        (self.repo / "link").symlink_to(self.repo / "tracked")
        record, inputs = self.lock()
        checkout = self.root / "checkout"
        source.isolated_checkout(self.repo, checkout, record, inputs)
        (self.repo / "tracked").write_text("changed after freezing")
        self.assertEqual((checkout / "link").resolve(), checkout / "tracked")
        self.assertEqual((checkout / "link").read_text(), "sample")

    def test_explicit_input_changes_reject_an_old_lock(self):
        external = self.root / "settings.json"
        external.write_text("original")
        record, inputs = self.lock(external)
        external.write_text("changed")
        self.assertNotEqual(self.lock(external)[0]["fingerprint"], record["fingerprint"])
        with self.assertRaisesRegex(ValueError, "构建输入.*变化"):
            source.isolated_checkout(self.repo, self.root / "checkout", record, inputs)

    def test_explicit_input_snapshot_can_be_read_without_the_original(self):
        external = self.root / "settings.json"
        external.write_text("original")
        record, _ = self.lock(external)
        self.assertTrue(hasattr(source, "snapshot_input_files"))
        copies = source.snapshot_input_files(record, self.root / "inputs")
        external.write_text("new host value")
        copy = Path(copies[str(external)])
        self.assertTrue(copy.is_relative_to(self.root / "inputs"))
        self.assertEqual(copy.read_text(), "original")

    def test_mutating_a_snapshot_rejects_evidence_that_uses_it(self):
        external = self.root / "settings.json"
        external.write_text("original")
        record, _ = self.lock(external)
        copies = source.snapshot_input_files(record, self.root / "inputs")
        copy = Path(copies[str(external)])
        copy.chmod(0o600)
        copy.write_text("driver changed the frozen input")
        with self.assertRaisesRegex(ValueError, "构建输入.*变化"):
            source.verify_input_files(record, copies)

    def test_snapshot_uses_declared_alias_and_keeps_executable_bits(self):
        original = self.root / "settings.sh"
        original.write_text("exit 0")
        original.chmod(0o755)
        alias = self.root / "configured.sh"
        alias.symlink_to(original)
        record, _ = self.lock(alias)
        copies = source.snapshot_input_files(record, self.root / "inputs")
        self.assertIn(str(alias), copies)
        self.assertEqual(Path(copies[str(alias)]).stat().st_mode & 0o777, 0o555)

    def test_changed_parent_symlink_rejects_even_byte_identical_external_inputs(self):
        left, right = self.root / "left", self.root / "right"
        for folder in (left, right):
            folder.mkdir()
            (folder / "settings.json").write_text("same content")
        alias = self.root / "configured"
        alias.symlink_to(left)
        record, _ = self.lock(alias / "settings.json")
        alias.unlink()
        alias.symlink_to(right)
        with self.assertRaisesRegex(ValueError, "构建输入.*变化"):
            source.verify_input_files(record)
        self.assertNotEqual(self.lock(alias / "settings.json")[0]["fingerprint"], record["fingerprint"])

    def test_absolute_path_dependency_inside_worktree_stays_inside_checkout(self):
        package = self.repo / "package"
        package.mkdir()
        (package / "pubspec.yaml").write_text("name: package\n")
        (self.repo / "pubspec.yaml").write_text(f"dependencies:\n  package:\n    path: '{package}'\n")
        record, inputs = self.lock()
        checkout = self.root / "checkout"
        source.isolated_checkout(self.repo, checkout, record, inputs)
        self.assertIn("path: package\n", (checkout / "pubspec.yaml").read_text())

    def test_quoted_dependency_path_with_hash_does_not_escape_checkout(self):
        package = self.root / "package #1"
        package.mkdir()
        (package / "pubspec.yaml").write_text("name: package\n")
        (self.repo / "pubspec.yaml").write_text('dependencies:\n  package:\n    path: "../package #1"  # local\n')
        record, inputs = self.lock()
        checkout = self.root / "checkout"
        source.isolated_checkout(self.repo, checkout, record, inputs)
        spec = (checkout / "pubspec.yaml").read_text()
        self.assertIn("path: ../path-dependencies/", spec)
        self.assertIn("# local", spec)

    def test_non_git_path_dependencies_freeze_transitive_paths_and_internal_links(self):
        package = self.root / "package"
        leaf = self.root / "leaf"
        package.mkdir()
        leaf.mkdir()
        (self.repo / "pubspec.yaml").write_text("dependencies:\n  package:\n    path: ../package\n")
        (package / "pubspec.yaml").write_text("dependencies:\n  leaf:\n    path: ../leaf\n")
        (leaf / "pubspec.yaml").write_text("name: leaf\n")
        (leaf / "asset").write_text("locked")
        (leaf / "asset-link").symlink_to("asset")
        record, inputs = self.lock()
        checkout = self.root / "checkout"
        source.isolated_checkout(self.repo, checkout, record, inputs)

        def dependency_of(path):
            relative = (path / "pubspec.yaml").read_text().split("path: ", 1)[1].strip()
            return (path / relative).resolve()

        frozen_leaf = dependency_of(dependency_of(checkout))
        self.assertTrue(frozen_leaf.is_relative_to(self.root / "path-dependencies"))
        (leaf / "asset").write_text("revised")
        self.assertTrue((frozen_leaf / "asset-link").exists())
        self.assertEqual((frozen_leaf / "asset-link").read_text(), "locked")

    def test_nested_build_source_is_frozen_without_package_build_artifacts(self):
        package = self.root / 'package'
        dart_source = package / 'lib/build/builder.dart'
        dart_source.parent.mkdir(parents=True)
        dart_source.write_text('library builder;')
        artifacts = package / 'build'
        artifacts.mkdir()
        (artifacts / 'generated').write_text('original build')
        (package / 'pubspec.yaml').write_text('name: package\n')
        (self.repo / 'pubspec.yaml').write_text('dependencies:\n  package: {path: ../package}\n')
        record, inputs = self.lock()
        source.isolated_checkout(self.repo, self.root / 'checkout', record, inputs)
        frozen = next((self.root / 'path-dependencies').iterdir())
        self.assertEqual((frozen / dart_source.relative_to(package)).read_text(), 'library builder;')
        self.assertFalse((frozen / artifacts.name).exists())
        (artifacts / 'generated').write_text('new build')
        self.assertEqual(self.lock()[0]['fingerprint'], record['fingerprint'])
        dart_source.write_text('library changed;')
        self.assertNotEqual(self.lock()[0]['fingerprint'], record['fingerprint'])


class PublicationTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.output = Path(folder.name)
        self.job = normalized_jobs("sample", [dict(scene="home", platform="macos", frame="main",
                                                   title="Sample", entry="Open", expected=["visible"])])[0]

    def make_run(self, name, created, *, broken=False):
        root = self.output / "runs" / name
        relative = image_path(self.job)
        image = root / relative
        image.parent.mkdir(parents=True)
        image.write_bytes(png())
        commit = "0123456789abcdef" * 2 + "01234567"
        key = self.job["key"]
        row = dict(key=key, image=relative, layer="flutter-content", caption="Home", observed=["visible"],
                   steps=["Open"], conditions=["Isolated"], device="Mac", runtime="macOS", logical_size=[2, 3],
                   build=commit, input_fingerprint="source", sha256=sha_file(image))
        manifest = dict(run_id=name, created=created, updated=created, scope="full", jobs=[self.job], frames={key: row},
                        sources={"sample": {"mode": "remote", "fingerprint": "source", "commit": commit}},
                        gaps=[], errors=[], resources=[])
        write_json(root / "manifest.json", manifest)
        (root / "index.html").write_text('<a href="details/sample--home--macos.html#frame">Open</a>'
                                        '<a href="review/report.html">Review</a>'
                                        '<a href="compare/index.html">Compare</a>')
        (root / "details").mkdir()
        (root / "details/sample--home--macos.html").write_text('<p id="wrong">Wrong</p>' if broken else '<p id="frame">Home</p>')
        (root / "review").mkdir()
        (root / "review/report.html").write_text('<p>Review</p>')
        (root / "compare").mkdir()
        (root / "compare/index.html").write_text('<p>Compare</p>')
        write_json(root / "navigation.json", {"manifest_sha256": rendered_manifest_sha256(manifest), "errors": []})
        return root, manifest

    def latest_run(self):
        return read_json(self.output / "latest-complete.json")["run_id"]

    def test_ineligible_current_run_falls_back_to_latest_navigable_run(self):
        older, before = self.make_run("older", "2026-11-29T00:00:00+00:00")
        self.make_run("prior", "2026-11-30T00:00:00+00:00", broken=True)
        missing, _ = self.make_run("prior-missing", "2026-11-30T05:00:00+00:00")
        (missing / "index.html").unlink()
        current, manifest = self.make_run("current", "2026-12-01T00:00:00+00:00")
        publish(current, self.output, manifest, True)
        self.assertFalse(publish(current, self.output, manifest, False))
        self.assertEqual(self.latest_run(), older.name)
        self.assertIn("runs/older/index.html", (self.output / "index.html").read_text())

    def test_return_reports_whether_the_given_run_owns_the_latest_entry(self):
        older, before = self.make_run("older", "2026-11-29T00:00:00+00:00")
        newer, after = self.make_run("newer", "2026-11-30T00:00:00+00:00")
        self.assertTrue(publish(newer, self.output, after, True))
        self.assertFalse(publish(older, self.output, before, True))
        self.assertEqual(self.latest_run(), newer.name)

    def test_fresh_run_replaces_a_newer_pointer_with_broken_navigation(self):
        older, before = self.make_run("older", "2026-11-29T00:00:00+00:00")
        newer, after = self.make_run("newer", "2026-11-30T00:00:00+00:00")
        publish(newer, self.output, after, True)
        (newer / "index.html").unlink()
        self.assertTrue(publish(older, self.output, before, True))
        self.assertEqual(self.latest_run(), older.name)

    def test_revalidation_of_old_run_restores_the_newest_valid_fallback(self):
        older, before = self.make_run("older", "2026-11-29T00:00:00+00:00")
        middle, _ = self.make_run("middle", "2026-11-30T00:00:00+00:00")
        newer, after = self.make_run("newer", "2026-12-01T00:00:00+00:00")
        publish(newer, self.output, after, True)
        (newer / "index.html").unlink()
        self.assertFalse(publish(older, self.output, before, True))
        self.assertEqual(self.latest_run(), middle.name)

    def test_fallback_requires_the_index_to_link_to_the_run_details(self):
        good, _ = self.make_run("older", "2026-11-29T00:00:00+00:00")
        disconnected, _ = self.make_run("disconnected", "2026-11-30T00:00:00+00:00")
        (disconnected / "index.html").write_text('<a href="review/report.html">Review</a>')
        current, manifest = self.make_run("current", "2026-12-01T00:00:00+00:00")
        publish(current, self.output, manifest, True)
        self.assertFalse(publish(current, self.output, manifest, False))
        self.assertEqual(self.latest_run(), good.name)

    def test_fallback_ignores_a_resumed_run_before_final_render(self):
        good, _ = self.make_run('older', '2026-11-29T00:00:00+00:00')
        interrupted, completed = self.make_run('interrupted', '2026-11-30T00:00:00+00:00')
        completed['locale'] = 'zh-Hans'
        completed['sources']['sample'].update(branch='refs/heads/main', resolved_at=completed['created'])
        planned = completed | {'frames': {}}
        write_json(interrupted / 'manifest.json', planned)
        self.assertFalse(finalize(interrupted, planned, self.output, self.output)['capture_complete'])
        write_json(interrupted / 'manifest.json', completed)

        current, manifest = self.make_run('current', '2026-12-01T00:00:00+00:00')
        self.assertFalse(publish(current, self.output, manifest, False))
        self.assertEqual(self.latest_run(), good.name)

    def test_fallback_accepts_an_existing_completed_legacy_run(self):
        prior, complete = self.make_run('prior', '2026-11-30T00:00:00+00:00')
        write_json(prior / 'navigation.json', {'errors': []})
        write_json(prior / 'summary.json', {'run_id': prior.name, 'capture_complete': True,
                   'frames': len(complete['frames']), 'navigation_errors': 0})
        current, manifest = self.make_run('current', '2026-12-01T00:00:00+00:00')
        self.assertFalse(publish(current, self.output, manifest, False))
        self.assertEqual(self.latest_run(), prior.name)

    def test_fallback_stays_eligible_after_noop_cleanup(self):
        from unittest.mock import patch

        from ui_atlas.runner import cleanup

        prior, complete = self.make_run('prior', '2026-11-30T00:00:00+00:00')
        with patch('ui_atlas.runner.now', return_value='2026-12-02T00:00:00+00:00'):
            cleanup(prior, complete)
        current, manifest = self.make_run('current', '2026-12-01T00:00:00+00:00')
        self.assertFalse(publish(current, self.output, manifest, False))
        self.assertEqual(self.latest_run(), prior.name)

    def test_missing_pointer_recovers_the_newest_completed_run(self):
        older, before = self.make_run("older", "2026-11-29T00:00:00+00:00")
        newer, after = self.make_run("newer", "2026-11-30T00:00:00+00:00")
        publish(newer, self.output, after, True)
        (self.output / "latest-complete.json").unlink()
        self.assertFalse(publish(older, self.output, before, True))
        self.assertEqual(self.latest_run(), newer.name)

    def test_stale_valid_pointer_does_not_hide_the_newest_completed_run(self):
        older, before = self.make_run("older", "2026-11-29T00:00:00+00:00")
        publish(older, self.output, before, True)
        middle, between = self.make_run("middle", "2026-11-30T00:00:00+00:00")
        newest, _ = self.make_run("newest", "2026-12-01T00:00:00+00:00")
        self.assertFalse(publish(middle, self.output, between, True))
        self.assertEqual(self.latest_run(), newest.name)

    def test_malformed_review_keeps_the_original_available_for_replacement(self):
        root, manifest = self.make_run("review", "2026-12-01T00:00:00+00:00")
        manifest["locale"] = "zh-Hans"
        manifest["sources"]["sample"].update(branch="refs/heads/main", resolved_at=manifest["created"])
        submitted = root / "review/submitted.json"
        submitted.write_text('{"run_id":')
        key = self.job["key"]
        write_json(root / "evidence/ocr.json", {"frames": {key: {
            "lines": ["Home"], "sha256": manifest["frames"][key]["sha256"]}}})
        checked, review, capture_complete = render(root, manifest, self.output, self.output)
        self.assertTrue(capture_complete)
        self.assertFalse(review["complete"])
        self.assertEqual(review["missing_frames"], [key])
        self.assertIn("review-stale", {row["code"] for row in checked["warnings"]})
        self.assertEqual(submitted.read_text(), '{"run_id":')

    def test_broken_acceptance_link_blocks_both_report_statuses(self):
        root, manifest = self.make_run("review", "2026-12-01T00:00:00+00:00")
        manifest["locale"] = "zh-Hans"
        manifest["sources"]["sample"].update(branch="refs/heads/main", resolved_at=manifest["created"])
        key = self.job["key"]
        checksum = manifest["frames"][key]["sha256"]
        write_json(root / "evidence/ocr.json", {"frames": {key: {"lines": ["Home"], "sha256": checksum}}})
        write_json(root / "review/submitted.json", {"run_id": root.name, "review_schema": 2,
                   "frames": [{"key": key, "sha256": checksum, "notes": "Seen", "status": "seen"}],
                   "details": [{"id": "sample/home/macos", "notes": "Visited",
                                "route": "index.html → details/sample--home--macos.html"}]})
        (root / "acceptance.html").write_text('<a href="missing.json">Missing</a>')
        result = finalize(root, manifest, self.output, self.output)
        self.assertEqual(result["navigation_errors"], 1)
        self.assertFalse(result["capture_complete"])
        self.assertFalse(result["review_complete"])
        self.assertFalse(read_json(root / "review/coverage.json")["complete"])
        self.assertIn("深入审核待完成", (root / "index.html").read_text())

    def test_lost_pointer_does_not_leave_the_rejected_latest_index(self):
        root, manifest = self.make_run('current', '2026-12-01T00:00:00+00:00')
        self.assertTrue(publish(root, self.output, manifest, True))
        (self.output / 'latest-complete.json').unlink()
        self.assertFalse(publish(root, self.output, manifest, False))
        self.assertNotIn('runs/current/index.html', (self.output / 'index.html').read_text())

    def test_stale_frame_does_not_hide_other_saved_audit_evidence(self):
        root, manifest = self.make_run('review', '2026-12-01T00:00:00+00:00')
        manifest['locale'] = 'zh-Hans'
        manifest['sources']['sample'].update(branch='refs/heads/main', resolved_at=manifest['created'])
        key = self.job['key']
        other = self.job | {'frame': 'after', 'key': key.removesuffix('main') + 'after'}
        manifest['jobs'].append(other)
        new_image = root / image_path(other)
        new_image.write_bytes(png((90, 40, 130)))
        old_checksum = manifest['frames'][key]['sha256']
        manifest['frames'][other['key']] = manifest['frames'][key] | {
            'key': other['key'], 'image': image_path(other), 'sha256': sha_file(new_image)}
        write_json(root / 'evidence/ocr.json', {'frames': {row['key']: {'lines': [], 'sha256': row['sha256']}
                   for row in manifest['frames'].values()}})
        audit = {'run_id': root.name, 'review_schema': 2,
                 'frames': [{'key': key, 'sha256': old_checksum, 'notes': 'Still valid', 'status': 'seen'},
                            {'key': other['key'], 'sha256': old_checksum, 'notes': 'Old image', 'status': 'seen'}],
                 'details': [{'id': 'sample/home/macos', 'notes': 'Visited',
                              'route': 'index.html → details/sample--home--macos.html'}]}
        submitted = root / 'review/submitted.json'
        write_json(submitted, audit)
        checked, review, capture_complete = render(root, manifest, self.output, self.output)
        self.assertTrue(capture_complete)
        self.assertFalse(review['complete'])
        self.assertEqual([row['key'] for row in review['frames']], [key])
        self.assertEqual(review['missing_frames'], [other['key']])
        self.assertIn('review-stale', {row['code'] for row in checked['warnings']})
        self.assertEqual(read_json(submitted), audit)

    def test_reading_run_does_not_follow_an_external_symlink(self):
        from ui_atlas.cli import root_for

        outside = self.output / 'outside'
        write_json(outside / 'manifest.json', {'run_id': 'linked'})
        output = self.output / 'catalog'
        (output / 'runs').mkdir(parents=True)
        (output / 'runs' / 'linked').symlink_to(outside, target_is_directory=True)
        with self.assertRaises(ValueError):
            root_for(output, 'linked')

    def test_review_can_render_a_no_action_frame_with_null_trace(self):
        root, manifest = self.make_run('review', '2026-12-01T00:00:00+00:00')
        manifest['locale'] = 'zh-Hans'
        manifest['sources']['sample'].update(branch='refs/heads/main', resolved_at=manifest['created'])
        key = self.job['key']
        checksum = manifest['frames'][key]['sha256']
        write_json(root / 'evidence/ocr.json', {'frames': {key: {'lines': [], 'sha256': checksum}}})
        write_json(root / 'review/submitted.json', {'run_id': root.name, 'review_schema': 2,
                   'frames': [{'key': key, 'sha256': checksum, 'notes': 'Seen', 'status': 'seen', 'trace': None}],
                   'details': [{'id': 'sample/home/macos', 'notes': 'Visited',
                                'route': 'index.html → details/sample--home--macos.html'}]})
        _, review, _ = render(root, manifest, self.output, self.output)
        self.assertTrue(review['complete'])
