"""files 文件浏览测试：列目录、读文本、改名、删除、压缩、设备标识校验（全部离线，用临时目录）。"""
import pathlib
import tempfile
import unittest
import zipfile
from unittest import mock

from guard import config, files

# 部署产物（不在仓库里，也不受测试沙箱重定向影响）：真机上的设备允许清单。
# 用来把"这条部署前提没满足"显式标成 skip，而不是让整仓测试长期挂一条红。
_REAL_DEVICE_ALLOWLIST = pathlib.Path.home() / 'AI' / 'Core' / 'state' / 'device-allowlist'


class ListDirTest(unittest.TestCase):
    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp(prefix='guard-files-test-'))
        (self.root / 'zeta').mkdir()
        (self.root / 'Alpha').mkdir()
        (self.root / 'beta.md').write_text('# 标题\n正文', encoding='utf-8')
        (self.root / 'a.txt').write_text('hello', encoding='utf-8')
        (self.root / '.hidden').write_text('x', encoding='utf-8')

    def tearDown(self):
        import shutil
        shutil.rmtree(self.root, ignore_errors=True)

    def test_dirs_first_and_name_order(self):
        data = files.list_dir(str(self.root))
        self.assertTrue(data['ok'])
        names = [e['name'] for e in data['entries']]
        self.assertEqual(names, ['Alpha', 'zeta', 'a.txt', 'beta.md'])
        self.assertEqual(data['path'], str(self.root))
        self.assertTrue(data['parent'])
        self.assertTrue(data['roots'], '快捷入口不能为空')

    def test_hidden_excluded_by_default(self):
        plain = files.list_dir(str(self.root))
        self.assertNotIn('.hidden', [e['name'] for e in plain['entries']])
        self.assertEqual(plain['hiddenCount'], 1)
        self.assertFalse(plain['hiddenShown'])
        shown = files.list_dir(str(self.root), show_hidden=True)
        self.assertIn('.hidden', [e['name'] for e in shown['entries']])
        self.assertTrue(shown['hiddenShown'])

    def test_entry_fields(self):
        data = files.list_dir(str(self.root))
        by_name = {e['name']: e for e in data['entries']}
        self.assertTrue(by_name['Alpha']['dir'])
        self.assertEqual(by_name['Alpha']['sizeText'], '')
        self.assertEqual(by_name['a.txt']['size'], 5)
        self.assertEqual(by_name['a.txt']['sizeText'], '5 B')
        self.assertEqual(by_name['beta.md']['suffix'], '.md')
        self.assertRegex(by_name['beta.md']['mtime'], r'^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$')

    def test_limit_marks_truncated(self):
        data = files.list_dir(str(self.root), limit=2)
        self.assertEqual(data['count'], 2)
        self.assertTrue(data['truncated'])

    def test_missing_path_is_not_ok(self):
        data = files.list_dir(str(self.root / 'nope'))
        self.assertFalse(data['ok'])
        self.assertEqual(data['error'], 'path-not-found')
        self.assertTrue(data['message'])
        self.assertEqual(files.status_for(data['error']), 404)

    def test_file_is_not_a_directory(self):
        data = files.list_dir(str(self.root / 'a.txt'))
        self.assertFalse(data['ok'])
        self.assertEqual(data['error'], 'not-a-directory')
        self.assertEqual(files.status_for(data['error']), 400)


class ReadFileTest(unittest.TestCase):
    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp(prefix='guard-files-read-'))
        self.md = self.root / 'note.md'
        self.md.write_text('# 标题\n\n- 项目一\n', encoding='utf-8')
        self.bin = self.root / 'pic.png'
        self.bin.write_bytes(b'\x89PNG\x00\x01\x02\x00binary')
        self.unknown = self.root / 'data.xyz'
        self.unknown.write_text('plain utf-8 text', encoding='utf-8')
        self.big = self.root / 'big.txt'
        self.big.write_text('a' * 5000, encoding='utf-8')

    def tearDown(self):
        import shutil
        shutil.rmtree(self.root, ignore_errors=True)

    def test_markdown(self):
        data = files.read_file(str(self.md))
        self.assertTrue(data['ok'])
        self.assertEqual(data['kind'], 'text')
        self.assertTrue(data['markdown'])
        self.assertIn('标题', data['text'])
        self.assertFalse(data['truncated'])

    def test_html_file_reported_as_html(self):
        page = self.root / 'page.html'
        page.write_text('<h1>标题</h1><p>正文</p>', encoding='utf-8')
        data = files.read_file(str(page))
        self.assertTrue(data['ok'])
        self.assertEqual(data['kind'], 'html')
        self.assertFalse(data['markdown'])
        self.assertIn('<h1>', data['text'])

    def test_binary_returns_no_text(self):
        data = files.read_file(str(self.bin))
        self.assertTrue(data['ok'])
        self.assertEqual(data['kind'], 'binary')
        self.assertIsNone(data['text'])
        self.assertTrue(data['message'])

    def test_unknown_suffix_sniffed_as_text(self):
        data = files.read_file(str(self.unknown))
        self.assertEqual(data['kind'], 'text')
        self.assertIn('plain utf-8', data['text'])

    def test_truncated_respects_limit(self):
        data = files.read_file(str(self.big), limit=100)
        self.assertTrue(data['truncated'])
        self.assertEqual(data['shownBytes'], 100)
        self.assertEqual(len(data['text']), 100)
        self.assertEqual(data['size'], 5000)

    def test_limit_never_exceeds_cap(self):
        data = files.read_file(str(self.big), limit=10 ** 9)
        self.assertEqual(data['limit'], files.MAX_TEXT_BYTES)

    def test_missing_and_directory(self):
        self.assertEqual(files.read_file(str(self.root / 'nope'))['error'], 'path-not-found')
        self.assertEqual(files.read_file(str(self.root))['error'], 'not-a-file')


class DeviceGateTest(unittest.TestCase):
    def _with_list(self, text):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix='guard-allow-')) / 'allowlist'
        if text is not None:
            tmp.write_text(text, encoding='utf-8')
        return tmp

    def test_missing_list_denies_everything(self):
        with mock.patch.object(config, 'DEVICE_ALLOWLIST', self._with_list(None)):
            self.assertFalse(files.allowed_device('b03a66d85b6472f0'))
            self.assertFalse(files.allowed_device(''))

    def test_empty_list_denies(self):
        with mock.patch.object(config, 'DEVICE_ALLOWLIST', self._with_list('\n  \n')):
            self.assertFalse(files.allowed_device('anything'))

    def test_match_is_case_insensitive(self):
        with mock.patch.object(config, 'DEVICE_ALLOWLIST', self._with_list('B03A66D85B6472F0\n')):
            self.assertTrue(files.allowed_device('b03a66d85b6472f0'))
            self.assertTrue(files.allowed_device('  B03a66d85b6472f0 '))
            self.assertFalse(files.allowed_device('deadbeef'))

    def test_lan_and_local_waive_token(self):
        """本机与局域网来源不看令牌；隧道来源仍按清单。"""
        self.assertTrue(files.peer_trusted('127.0.0.1'))
        self.assertTrue(files.peer_trusted('::1'))
        with mock.patch.object(config, 'DEVICE_ALLOWLIST', self._with_list(None)), \
                mock.patch.object(files, 'peer_via', return_value='lan'):
            self.assertTrue(files.device_ok('192.168.1.50', 'deadbeef'))
        with mock.patch.object(config, 'DEVICE_ALLOWLIST', self._with_list('b03a66d85b6472f0\n')):
            with mock.patch.object(files, 'peer_via', return_value='tunnel'):
                self.assertFalse(files.peer_trusted('192.168.1.30'))
                self.assertFalse(files.device_ok('192.168.1.30', 'deadbeef'))
                self.assertTrue(files.device_ok('192.168.1.30', 'b03a66d85b6472f0'))
        with mock.patch.object(files, 'peer_via', return_value='lan'):
            self.assertFalse(files.peer_trusted('8.8.8.8'))

    def test_management_gate_lets_lan_through(self):
        """_device_denied 对局域网来源直接放行，隧道来源仍回 401。"""
        from guard import http_base
        h = http_base.BaseHandler.__new__(http_base.BaseHandler)
        h.headers = {}
        sent = {}
        h.send_json = lambda data, code=200: sent.update(data=data, code=code)
        h.client_address = ('127.0.0.1', 0)
        self.assertFalse(h._device_denied())
        h.client_address = ('192.168.1.50', 0)
        with mock.patch.object(config, 'DEVICE_ALLOWLIST', self._with_list(None)), \
                mock.patch.object(files, 'peer_via', return_value='lan'):
            self.assertFalse(h._device_denied())
        with mock.patch.object(config, 'DEVICE_ALLOWLIST', self._with_list(None)), \
                mock.patch.object(files, 'peer_via', return_value='tunnel'):
            self.assertTrue(h._device_denied())
        self.assertEqual(sent['code'], 401)

    @unittest.skipUnless(_REAL_DEVICE_ALLOWLIST.exists(),
                         f'本机未部署设备允许清单：{_REAL_DEVICE_ALLOWLIST}')
    def test_real_allowlist_present_on_this_machine(self):
        """部署前提：这台 Mac 上真的有设备允许清单。
        跑测试时整个状态目录被指到临时目录（见 tests/__init__.py），所以这条必须按机器的真实路径查；
        用 config.DEVICE_ALLOWLIST 会永远指向沙箱空目录，等于没测。
        2026-11-15 起改成 skipUnless：清单属于部署产物，不在仓库里，新机器/CI 上没部署时
        只跳过这一条，断言本体不变。"""
        real = _REAL_DEVICE_ALLOWLIST
        self.assertTrue(real.exists(), f'缺少设备允许清单：{real}')


class HelperTest(unittest.TestCase):
    def test_size_text(self):
        self.assertEqual(files.size_text(0), '0 B')
        self.assertEqual(files.size_text(1023), '1023 B')
        self.assertEqual(files.size_text(1024), '1.0 KB')
        self.assertEqual(files.size_text(1024 * 1024 * 3), '3.0 MB')
        self.assertEqual(files.size_text(None), '')

    def test_int_param_clamps(self):
        self.assertEqual(files.int_param({}, 'limit', 20, 1, 100), 20)
        self.assertEqual(files.int_param({'limit': ['5']}, 'limit', 20, 1, 100), 5)
        self.assertEqual(files.int_param({'limit': ['0']}, 'limit', 20, 1, 100), 1)
        self.assertEqual(files.int_param({'limit': ['9999']}, 'limit', 20, 1, 100), 100)
        self.assertEqual(files.int_param({'limit': ['9e9']}, 'limit', 20, 1, 100), 20)
        self.assertEqual(files.int_param({'limit': ['abc']}, 'limit', 20, 1, 100), 20)

    def test_resolve_defaults_and_expands(self):
        self.assertEqual(files.resolve(''), files.resolve(files.DEFAULT_LANDING))
        self.assertTrue(str(files.resolve('~/x')).endswith('/x'))
        self.assertTrue(files.resolve('/etc').is_absolute())

    def test_root_dir_has_no_parent(self):
        data = files.list_dir('/')
        self.assertTrue(data['ok'], data)
        self.assertIsNone(data['parent'], '根目录不能再往回退')

    def test_quick_roots_absolute(self):
        roots = files.quick_roots()
        self.assertEqual(roots[0]['name'], 'AI')
        for item in roots:
            self.assertTrue(item['path'].startswith('/'))


class MutateTest(unittest.TestCase):
    # 改名与删除：删除只搬进临时废纸篓，绝不碰真实文件，也绝不抹除内容。

    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp(prefix='guard-mutate-test-'))
        self.trash = self.root / 'trash'
        self.trash.mkdir()
        self.working = self.root / 'work'
        self.working.mkdir()
        (self.working / 'note.md').write_text('# 标题', encoding='utf-8')
        (self.working / 'taken.txt').write_text('x', encoding='utf-8')
        patcher = mock.patch.object(files, 'TRASH_DIR', self.trash)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_rename_moves_within_same_dir(self):
        data = files.rename_entry(str(self.working / 'note.md'), 'renamed.md')
        self.assertTrue(data['ok'], data)
        self.assertEqual(data['path'], str(self.working / 'renamed.md'))
        self.assertFalse((self.working / 'note.md').exists())
        self.assertEqual((self.working / 'renamed.md').read_text(encoding='utf-8'), '# 标题')

    def test_rename_rejects_existing_name(self):
        data = files.rename_entry(str(self.working / 'note.md'), 'taken.txt')
        self.assertFalse(data['ok'])
        self.assertEqual(data['error'], 'name-taken')
        self.assertEqual(files.status_for(data['error']), 409)
        self.assertTrue((self.working / 'note.md').exists(), '撞名必须原样留下')

    def test_rename_rejects_names_with_path(self):
        for bad in ('', '  ', '../escape.md', 'a/b.md'):
            data = files.rename_entry(str(self.working / 'note.md'), bad)
            self.assertFalse(data['ok'], bad)
            self.assertEqual(data['error'], 'bad-name', bad)
        self.assertTrue((self.working / 'note.md').exists())

    def test_rename_missing_path(self):
        data = files.rename_entry(str(self.working / 'nope.md'), 'x.md')
        self.assertFalse(data['ok'])
        self.assertEqual(data['error'], 'path-not-found')

    def test_delete_moves_to_trash(self):
        data = files.delete_entry(str(self.working / 'note.md'))
        self.assertTrue(data['ok'], data)
        self.assertTrue(data['trashed'])
        self.assertFalse((self.working / 'note.md').exists())
        self.assertEqual([f.name for f in self.trash.iterdir()], ['note.md'])

    def test_delete_avoids_trash_name_collision(self):
        (self.trash / 'note.md').write_text('旧版本', encoding='utf-8')
        data = files.delete_entry(str(self.working / 'note.md'))
        self.assertTrue(data['ok'], data)
        self.assertNotEqual(data['path'], str(self.trash / 'note.md'))
        self.assertEqual((self.trash / 'note.md').read_text(encoding='utf-8'), '旧版本')

    def test_delete_refuses_entries_already_in_trash(self):
        (self.trash / 'gone.md').write_text('x', encoding='utf-8')
        data = files.delete_entry(str(self.trash / 'gone.md'))
        self.assertFalse(data['ok'])
        self.assertEqual(data['error'], 'already-in-trash')

    def test_quick_roots_drop_media_folders(self):
        names = [r[0] for r in files.QUICK_ROOTS]
        self.assertEqual(names, ['AI', '下载', '文稿', '桌面'])
        self.assertEqual(dict(files.QUICK_ROOTS)['文稿'], '~/Documents')
        self.assertEqual(files.QUICK_ROOTS[0][1], '~/AI')


class CompressTest(unittest.TestCase):
    # 压缩：产物 <原名>.zip 放在源旁边；撞名拒绝、超限拒绝，都不留半截文件。

    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp(prefix='guard-compress-test-'))
        (self.root / 'docs').mkdir()
        (self.root / 'docs' / 'note.md').write_text('# 标题', encoding='utf-8')
        (self.root / 'docs' / 'sub').mkdir()
        (self.root / 'docs' / 'sub' / 'a.txt').write_text('hello', encoding='utf-8')
        (self.root / 'single.txt').write_text('one file', encoding='utf-8')

    def tearDown(self):
        import shutil
        shutil.rmtree(self.root, ignore_errors=True)

    def test_compress_directory_keeps_top_folder(self):
        data = files.compress_entry(str(self.root / 'docs'))
        self.assertTrue(data['ok'], data)
        self.assertEqual(data['path'], str(self.root / 'docs.zip'))
        self.assertEqual(data['entries'], 2)
        with zipfile.ZipFile(data['path']) as pack:
            self.assertEqual(sorted(pack.namelist()), ['docs/note.md', 'docs/sub/a.txt'])
            self.assertEqual(pack.read('docs/sub/a.txt'), b'hello')

    def test_compress_single_file(self):
        data = files.compress_entry(str(self.root / 'single.txt'))
        self.assertTrue(data['ok'], data)
        self.assertEqual(data['name'], 'single.txt.zip')
        with zipfile.ZipFile(data['path']) as pack:
            self.assertEqual(pack.namelist(), ['single.txt'])
            self.assertEqual(pack.read('single.txt'), b'one file')

    def test_compress_rejects_existing_zip(self):
        (self.root / 'docs.zip').write_text('old', encoding='utf-8')
        data = files.compress_entry(str(self.root / 'docs'))
        self.assertFalse(data['ok'])
        self.assertEqual(data['error'], 'name-taken')
        self.assertEqual((self.root / 'docs.zip').read_text(encoding='utf-8'), 'old',
                         '撞名必须原样留下，绝不覆盖')

    def test_compress_empty_dir_and_missing_path(self):
        (self.root / 'empty').mkdir()
        self.assertEqual(files.compress_entry(str(self.root / 'empty'))['error'], 'nothing-to-compress')
        self.assertEqual(files.compress_entry(str(self.root / 'nope'))['error'], 'path-not-found')

    def test_compress_too_large_leaves_no_trace(self):
        with mock.patch.object(files, 'MAX_COMPRESS_BYTES', 1):
            data = files.compress_entry(str(self.root / 'docs'))
        self.assertFalse(data['ok'])
        self.assertEqual(data['error'], 'too-large')
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ['docs', 'single.txt'],
                         '拒绝后目录里不能多出 zip 或临时文件')


class ZipPreviewTest(unittest.TestCase):
    # zip 预览：列条目 + 读条目文本，不落盘；坏 zip、缺条目、目录条目都有明确错误。

    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp(prefix='guard-zip-test-'))
        self.zip_path = self.root / 'pack.zip'
        with zipfile.ZipFile(self.zip_path, 'w') as pack:
            pack.writestr('dir/', '')
            pack.writestr('dir/note.md', '# 标题')
            pack.writestr('blob.bin', b'\x00\x01\x02')

    def tearDown(self):
        import shutil
        shutil.rmtree(self.root, ignore_errors=True)

    def test_zip_list_entries(self):
        data = files.zip_list(str(self.zip_path))
        self.assertTrue(data['ok'], data)
        names = [e['name'] for e in data['entries']]
        self.assertEqual(names, ['dir/', 'dir/note.md', 'blob.bin'])
        self.assertTrue(data['entries'][0]['dir'])
        self.assertEqual(data['count'], 3)

    def test_zip_read_text_entry(self):
        data = files.zip_read_entry(str(self.zip_path), 'dir/note.md')
        self.assertTrue(data['ok'], data)
        self.assertEqual(data['kind'], 'text')
        self.assertEqual(data['text'], '# 标题')
        self.assertTrue(data['markdown'])

    def test_zip_read_binary_entry_no_text(self):
        data = files.zip_read_entry(str(self.zip_path), 'blob.bin')
        self.assertTrue(data['ok'], data)
        self.assertEqual(data['kind'], 'binary')
        self.assertIsNone(data['text'])

    def test_zip_errors(self):
        self.assertEqual(files.zip_read_entry(str(self.zip_path), 'nope.txt')['error'], 'entry-not-found')
        self.assertEqual(files.zip_read_entry(str(self.zip_path), 'dir/')['error'], 'not-a-file')
        self.assertEqual(files.zip_list(str(self.root / 'nope.zip'))['error'], 'path-not-found')
        bad = self.root / 'bad.zip'
        bad.write_bytes(b'not a zip at all')
        self.assertEqual(files.zip_list(str(bad))['error'], 'not-a-zip')


class DlManifestTunnelTest(unittest.TestCase):
    """安装包清单要带当前隧道入口：聆在家取一次清单就能跟着 frp 节点走，不用重装。"""

    def test_versions_manifest_carries_tunnel(self):
        import json
        from guard.api.downloads import DownloadApi
        root = pathlib.Path(tempfile.mkdtemp(prefix='guard-dl-test-'))
        try:
            (root / 'versions.json').write_text(json.dumps({
                'schemaVersion': 1,
                'items': [{'project': 'music', 'packageName': 'com.lbzz.music'}],
            }), encoding='utf-8')
            sent = {}

            class Handler:
                def send_json(self, payload, code=200):
                    sent.update(payload=payload, code=code)

            with mock.patch.object(config, 'DL_ROOT', root), \
                    mock.patch.object(config, 'frp_server_host', lambda: '1.2.3.4'):
                DownloadApi._send_versions_with_tunnel(Handler(), '/dl/versions.json')
            self.assertEqual(sent['code'], 200)
            self.assertEqual(sent['payload']['tunnel'], 'http://1.2.3.4:16178')
            self.assertEqual(sent['payload']['items'][0]['project'], 'music')
        finally:
            import shutil
            shutil.rmtree(root, ignore_errors=True)

    def test_missing_manifest_is_not_found(self):
        from guard.api.downloads import DownloadApi
        root = pathlib.Path(tempfile.mkdtemp(prefix='guard-dl-test-'))
        try:
            sent = {}

            class Handler:
                def send_json(self, payload, code=200):
                    sent.update(payload=payload, code=code)

            with mock.patch.object(config, 'DL_ROOT', root):
                DownloadApi._send_versions_with_tunnel(Handler(), '/dl/versions.json')
            self.assertEqual(sent['code'], 404)
        finally:
            import shutil
            shutil.rmtree(root, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
