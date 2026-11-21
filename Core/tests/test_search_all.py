"""统一检索：全源合并、全词命中、单源坏了不影响其余源（2026-11-16）。"""
import json
import pathlib
import tempfile
import unittest
from unittest import mock

from guard import config, memory, search_all


DOC = """# 部署手册

## 装机

真机装机先跑构建，装完交用户验界面。

## 回滚

出问题回滚到上一版。
"""

MEMORY = """---
name: 部署教训
description: 装机前先备份
type: feedback
---

## 结论

部署前先备份配置，别直接覆盖。
"""

SKILL = """---
name: 部署技能
description: 一步步部署
---

# 部署

## 步骤

先构建，再安装。
"""

API = """# 安卓

<!-- route: GET /api/v1/android/build -->

### 调用地址

`GET {{base}}/api/v1/android/build`

### 入参

构建并安装，用于真机部署。
"""


class SearchAllTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = pathlib.Path(self.tmp.name)
        self.docs = base / 'Document'
        self.memory = base / 'memory'
        self.skills = base / 'skill'
        self.api = base / 'api-docs'
        for folder in (self.docs, self.memory, self.skills, self.api):
            folder.mkdir(parents=True)
        (self.docs / '部署.md').write_text(DOC, encoding='utf-8')
        (self.memory / 'deploy.md').write_text(MEMORY, encoding='utf-8')
        (self.skills / 'deploy').mkdir()
        (self.skills / 'deploy' / 'SKILL.md').write_text(SKILL, encoding='utf-8')
        (self.api / '安卓.md').write_text(API, encoding='utf-8')
        self.index = base / 'components.json'
        self.index.write_text(json.dumps({'ok': True, 'components': [{
            'name': 'FathomButton', 'zh': '按钮', 'purpose': '按钮：点一下执行一个动作',
            'params': 'text', 'usage': 'FathomButton(text = "保存")',
            'arguments': [{'name': 'text', 'type': 'String', 'default': '', 'note': '按钮文字'}],
            'notes': ['危险动作配 tone = Danger'], 'tokens': [], 'source': 'x.kt'}]},
            ensure_ascii=False), encoding='utf-8')
        self.tags = base / 'search-tags.json'
        self.tags.write_text(json.dumps({'version': 1, 'tags': {
            'doc:部署': ['部署', '装机'],
            'memory:deploy.md': ['部署'],
            'component:FathomButton': ['交互', '表单'],
            'skill:deploy': ['部署', '技能'],
        }}, ensure_ascii=False), encoding='utf-8')
        search_all._TAG_CACHE.update(sig=None, map={})
        self.patches = [
            mock.patch.object(config, 'AI_ROOT', base),
            mock.patch.object(config, 'DOCUMENT_ROOT', str(self.docs)),
            mock.patch.object(memory, 'ROOT', self.memory),
            mock.patch.object(config, 'SKILL_ROOT', str(self.skills)),
            mock.patch.object(config, 'API_DOC_ROOT', str(self.api)),
            mock.patch.object(config, 'COMPONENT_INDEX', str(self.index)),
            mock.patch.object(config, 'SEARCH_TAGS_FILE', str(self.tags)),
        ]
        for patch in self.patches:
            patch.start()

    def tearDown(self):
        for patch in self.patches:
            patch.stop()
        search_all._TAG_CACHE.update(sig=None, map={})
        self.tmp.cleanup()

    def test_six_sources_are_merged_in_fixed_order(self):
        got = search_all.search('部署')
        self.assertTrue(got['ok'])
        self.assertEqual([g['source'] for g in got['groups']], ['doc', 'memory', 'skill', 'api'])
        self.assertEqual(got['searched'], list(search_all.SOURCES))
        titles = {g['source']: [h['title'] for h in g['hits']] for g in got['groups']}
        # 文档按段出：同一份文档可能回多段，仍是同一标题
        self.assertEqual(set(titles['doc']), {'部署手册'})
        self.assertEqual(titles['memory'], ['部署教训'])
        self.assertEqual(titles['skill'], ['deploy'])

    def test_component_hits_carry_usage_and_ref(self):
        got = search_all.search('按钮')
        group = next(g for g in got['groups'] if g['source'] == 'component')
        hit = group['hits'][0]
        self.assertEqual(hit['title'], '按钮')
        self.assertIn('FathomButton(text', hit['body'])
        self.assertIn('components.get', hit['ref'])

    def test_every_term_must_appear(self):
        self.assertEqual(search_all.search('部署 不存在的词')['count'], 0)
        self.assertGreater(search_all.search('部署 装机')['count'], 0)

    def test_hit_body_is_section_not_whole_file(self):
        hit = search_all.search('回滚')['groups'][0]['hits'][0]
        self.assertIn('回滚', hit['body'])
        self.assertNotIn('真机装机先跑构建', hit['body'])

    def test_snippet_dropped_when_body_already_has_it(self):
        hit = search_all.search('回滚')['groups'][0]['hits'][0]
        self.assertEqual(hit['snippet'], '')
        self.assertIn('回滚', hit['body'])

    def test_weak_hit_keeps_whole_section_and_empty_tags_omitted(self):
        """弱命中（正文没有检索词）也回整节，不再只留开头的 300 字。"""
        got = search_all.search('部署')
        for group in got['groups']:
            for hit in group['hits']:
                self.assertLessEqual(len(hit['body']), search_all.API_BODY_MAX + 40)
                self.assertNotIn('未出现检索词', hit['body'])
                if 'tags' in hit:
                    self.assertTrue(hit['tags'])

    def test_clipped_body_says_how_much_is_left(self):
        long_text = '回滚' + 'x' * (search_all.BODY_MAX + 500)
        hit = search_all._hit('doc', 't', '', '', long_text, 'ref')
        self.assertIn('已截断', hit['body'])
        self.assertIn('全文按 ref 取', hit['body'])

    def test_budget_drop_is_reported_in_warnings(self):
        groups, dropped = search_all._fit_total(
            [{'source': 'doc', 'label': '文档', 'count': 3,
              'hits': [search_all._hit('doc', f't{i}', '', '', 'x' * 900, 'ref') for i in range(3)]}],
            budget=1200)
        self.assertEqual(dropped, 2)
        self.assertEqual(groups[0]['count'], 1)

    def test_dispatch_moves_warnings_into_envelope(self):
        """warnings 是信封保留键：留在 payload 里会被平铺丢掉，MCP 剥掉 data 后更看不到。"""
        from guard import tools
        op, payload, warnings = tools.dispatch(
            'GET', '/v1/search/all', {'q': ['部署'], 'source': ['doc']}, None)
        self.assertEqual(op, 'search')
        self.assertNotIn('warnings', payload)
        self.assertIsInstance(warnings, list)

    def test_tool_face_requires_source(self):
        """工具面必须点名检索类型（2026-11-21 用户定）：不给 source 直接 400，不全源全查。"""
        from guard import tools
        with self.assertRaises(tools.ToolError) as ctx:
            tools.dispatch('GET', '/v1/search/all', {'q': ['部署']}, None)
        self.assertEqual(ctx.exception.code, 'INVALID_ARGUMENT')
        self.assertIn('source', ctx.exception.message)

    def test_broken_source_only_warns(self):
        self.index.unlink()
        got = search_all.search('部署')
        self.assertTrue(got['ok'])
        self.assertIn('组件', [w['source'] for w in got['warnings']])
        self.assertTrue(got['groups'])

    def test_empty_query_returns_nothing(self):
        got = search_all.search('   ')
        self.assertEqual(got['count'], 0)
        self.assertEqual(got['groups'], [])

    def test_source_filter_returns_only_that_group(self):
        got = search_all.search('部署', sources='memory')
        self.assertEqual([g['source'] for g in got['groups']], ['memory'])
        self.assertEqual(got['searched'], ['memory'])

    def test_source_filter_accepts_comma_alias_and_chinese_label(self):
        # 多个类型、常见复数、中文标签都认，输出一律按固定组序
        self.assertEqual(search_all.parse_sources('docs, 技能'), ('doc', 'skill'))
        self.assertEqual(search_all.parse_sources(['api', 'memories']), ('memory', 'api'))
        self.assertEqual(search_all.parse_sources(''), search_all.SOURCES)

    def test_unknown_source_raises_with_allowed_list(self):
        with self.assertRaises(ValueError) as ctx:
            search_all.search('部署', sources='memroy')
        message = str(ctx.exception)
        self.assertIn('memroy', message)
        self.assertIn('memory', message)

    def test_tags_filter_and_all_must_match(self):
        # 文档带「部署+装机」，记忆只带「部署」：两标签一起给只剩文档
        got = search_all.search('部署', tags='部署,装机')
        self.assertEqual([g['source'] for g in got['groups']], ['doc'])
        self.assertEqual(got['tags'], ['部署', '装机'])
        # 只给一个标签时两源都在，且每条命中都带标签数组
        got = search_all.search('部署', tags='部署')
        self.assertEqual([g['source'] for g in got['groups']], ['doc', 'memory', 'skill'])
        for group in got['groups']:
            for hit in group['hits']:
                self.assertIn('部署', hit['tags'])

    def test_inline_hash_tag_equals_tags_param(self):
        inline = search_all.search('部署 #装机')
        explicit = search_all.search('部署', tags='装机')
        self.assertEqual(inline['count'], explicit['count'])
        self.assertEqual([g['source'] for g in inline['groups']],
                         [g['source'] for g in explicit['groups']])
        self.assertEqual(inline['query'], '部署 #装机')

    def test_hash_tags_can_be_mixed_with_tags_param(self):
        got = search_all.search('部署 #装机', tags='部署')
        self.assertEqual([g['source'] for g in got['groups']], ['doc'])

    def test_unknown_tag_warns_instead_of_failing(self):
        got = search_all.search('部署', tags='存在但没有内容带')
        self.assertTrue(got['ok'])
        self.assertEqual(got['count'], 0)
        reasons = ' '.join(w['reason'] for w in got['warnings'])
        self.assertIn('没有内容带这些标签', reasons)

    def test_tags_only_query_raises(self):
        # 标签只收窄，不能单独当检索词：给 q 至少一个词
        with self.assertRaises(ValueError):
            search_all.search('#装机')
        with self.assertRaises(ValueError):
            search_all.search('', tags='部署')

    def test_parse_tags_normalizes_separators_and_dedupe(self):
        self.assertEqual(search_all.parse_tags(['表单，交互、#表单']), ['表单', '交互'])
        self.assertEqual(search_all.parse_tags(''), [])

    def test_api_hit_carries_module_method_path(self):
        # App 靠这三个字段跳到菜单里同一页接口文档
        got = search_all.search('构建并安装', sources='api')
        hit = got['groups'][0]['hits'][0]
        self.assertEqual(hit['module'], '安卓')
        self.assertEqual(hit['method'], 'GET')
        self.assertEqual(hit['path'], '/api/v1/android/build')

    def test_api_body_is_not_clipped_at_1200(self):
        # 接口文档一条就是参数表全文：1200 字截断会把表截半截
        long_block = '### 入参\n\n' + '\n'.join(f'| `p{i}` | 查询串 | string | 否 | 第 {i} 个参数说明 |'
                                              for i in range(80))
        (self.api / '安卓.md').write_text(
            f'# 安卓\n\n<!-- route: GET /v1/long -->\n\n{long_block}\n', encoding='utf-8')
        self.assertGreater(len(long_block), search_all.BODY_MAX)
        hit = search_all.search('第 79 个参数说明', sources='api')['groups'][0]['hits'][0]
        self.assertNotIn('截断', hit['body'])
        self.assertIn('p79', hit['body'])
        self.assertGreater(len(hit['body']), search_all.BODY_MAX)

    def test_api_body_still_clipped_at_api_max(self):
        long_block = '### 入参\n\n' + '\n'.join(f'第 {i} 行参数说明，再补一些填充文字。' for i in range(300))
        (self.api / '安卓.md').write_text(
            f'# 安卓\n\n<!-- route: GET /v1/long -->\n\n{long_block}\n', encoding='utf-8')
        hit = search_all.search('填充文字', sources='api')['groups'][0]['hits'][0]
        self.assertIn('截断', hit['body'])
        self.assertLessEqual(len(hit['body']), search_all.API_BODY_MAX + 40)

    def test_title_only_hit_falls_back_to_section_with_content(self):
        # 词只出现在 H1（记忆文档常见：# 标题 + ## 事实），别回一个只有标题的空段
        (self.memory / 'topic.md').write_text(
            '---\nname: 恒力石化量能\ndescription: 标题命中\n---\n\n'
            '# 恒力石化（600346）量能特性\n\n## 事实\n\n缩量口径：量比降到 0.7 以下才叫极致。\n',
            encoding='utf-8')
        got = search_all.search('恒力石化', sources='memory')
        hit = next(h for h in got['groups'][0]['hits'] if h['title'] == '恒力石化量能')
        self.assertIn('缩量口径', hit['body'])
        self.assertNotEqual(hit['body'].strip(), '# 恒力石化（600346）量能特性')

    def test_colloquial_phrase_hits_memory(self):
        # 用户不会按标题原话问：「跑飞了怎么办」要能命中「跑飞与熔断」那条
        (self.memory / 'fuse.md').write_text(
            '---\nname: agent-runaway-loop-fuses\ndescription: 跑飞与自指循环的熔断\n---\n\n'
            '# 跑飞熔断\n\n## 三层防护\n\n跑飞时先看指纹滑窗是否误触发。\n', encoding='utf-8')
        got = search_all.search('跑飞了怎么办', sources='memory')
        self.assertEqual(got['groups'][0]['hits'][0]['title'], 'agent-runaway-loop-fuses')

    def test_split_phrase_hits_memory(self):
        # 「音乐播放页」在正文里写成「音乐 App 的播放页」：整词不出现也要能进，否则最该回的以关联度 0 被丢
        (self.memory / 'player.md').write_text(
            '---\nname: music-player\ndescription: 音乐 App 的播放页口径\n---\n\n'
            '# 播放页\n\n## 通知栏\n\n音乐 App 的播放页通知栏收起态要 MediaStyle 三键。\n', encoding='utf-8')
        got = search_all.search('音乐播放页', sources='memory')
        self.assertEqual(got['groups'][0]['hits'][0]['title'], 'music-player')

    def test_mentions_keeps_literal_priority(self):
        # 二元组只救「换个说法」，不抢字面命中的排序：字面出现两次的多算
        self.assertEqual(search_all._mentions('缩量', '缩量极致与缩量确认'), 2)
        self.assertEqual(search_all._mentions('字体倍率', '字体大小与倍率'), 1)
        self.assertEqual(search_all._mentions('字体倍率', '字体'), 0)
        self.assertEqual(search_all._mentions('abc', 'xabcx'), 1)

    def test_relevance_prefers_title_then_subtitle_then_body(self):
        # 标题就是检索词 > 标题包含 > 副标题 > 标签 > 片段 > 正文
        exact = search_all._relevance(['按钮'], '按钮', '', [], '', '')
        in_title = search_all._relevance(['按钮'], '图标按钮', '', [], '', '')
        in_subtitle = search_all._relevance(['按钮'], '组件 · X', '按钮', [], '', '')
        in_tags = search_all._relevance(['按钮'], '别的', '', ['按钮'], '', '')
        in_body = search_all._relevance(['按钮'], '别的', '', [], '', '这里提到按钮')
        self.assertEqual(exact, search_all.FIELD_WEIGHTS['title_exact'])
        self.assertGreater(exact, in_title)
        self.assertGreater(in_title, in_subtitle)
        self.assertGreater(in_subtitle, in_tags)
        self.assertGreater(in_tags, in_body)
        # 多词按词累加：标题同时含两个词，比只含一个的高
        self.assertGreater(search_all._relevance(['按钮', '图标'], '按钮图标', '', [], '', ''),
                           search_all._relevance(['按钮', '图标'], '图标集', '', [], '', ''))

    def test_component_exact_title_ranks_first(self):
        # 文件里「图标按钮」在前，但标题正好是「按钮」的必须排第一
        data = json.loads(self.index.read_text(encoding='utf-8'))
        data['components'].insert(0, {
            'name': 'IconButton', 'zh': '图标按钮', 'purpose': '按钮：图标在前、文字在后',
            'params': '', 'usage': 'IconButton(icon = Icons.Add)', 'arguments': [],
            'notes': [], 'tokens': [], 'source': 'x.kt'})
        self.index.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
        hits = search_all.search('按钮', sources='component')['groups'][0]['hits']
        self.assertEqual(hits[0]['title'], '按钮')
        self.assertGreater(hits[0]['score'], hits[1]['score'])

    def test_doc_section_titled_with_query_ranks_first(self):
        (self.docs / '界面指南.md').write_text(
            '# 界面指南\n\n## 其他\n\n按钮要留足点击区域。按钮不能太小。\n\n'
            '## 按钮\n\n按钮样式见设计规范。\n', encoding='utf-8')
        hits = search_all.search('按钮', sources='doc')['groups'][0]['hits']
        self.assertEqual(hits[0]['subtitle'], '按钮')
        self.assertGreater(hits[0]['score'], hits[1]['score'])

    def test_component_hits_matching_only_summary_are_dropped(self):
        # 组件索引的 summary 也会参与匹配，但它不在回给调用方的字段里；
        # 只靠它命中的条目关联度为 0，回出去等于空命中
        data = json.loads(self.index.read_text(encoding='utf-8'))
        data['components'].append({
            'name': 'CardX', 'zh': '卡片', 'summary': '和按钮一起用', 'purpose': '展示内容',
            'params': '', 'usage': 'CardX()', 'arguments': [], 'notes': [], 'tokens': [],
            'source': 'x.kt'})
        self.index.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
        hits = search_all.search('按钮', sources='component')['groups'][0]['hits']
        self.assertNotIn('卡片', [hit['title'] for hit in hits])

    def test_weak_memory_hits_are_cut_by_source_score(self):
        # 标题/描述就带「字体」的留下；只是正文顺带提一句的按源分砍掉
        (self.memory / 'stated.md').write_text(
            '---\nname: 字体规范\ndescription: 字号与字体\n---\n\n# 字体规范\n\n界面字体只认两档。\n',
            encoding='utf-8')
        (self.memory / 'aside.md').write_text(
            '---\nname: 其他事项\ndescription: 无关\n---\n\n# 其他\n\n这里顺便提到字体一次。\n',
            encoding='utf-8')
        hits = search_all.search('字体', sources='memory')['groups'][0]['hits']
        self.assertEqual([hit['title'] for hit in hits], ['字体规范'])

    def test_uniform_cut_drops_dense_source_but_weak_fields(self):
        # 源分只看词频：正文提八次和标题命中一样高；统一关联度再看字段，沾边的被砍
        (self.memory / 'aside.md').write_text(
            '---\nname: 杂记\ndescription: 无关\n---\n\n# 杂记\n\n'
            '部署 部署 部署 部署 部署 部署 部署 部署。\n', encoding='utf-8')
        hits = search_all.search('部署', sources='memory')['groups'][0]['hits']
        titles = [hit['title'] for hit in hits]
        self.assertIn('部署教训', titles)
        self.assertNotIn('杂记', titles)

    def test_single_letter_terms_are_ignored(self):
        # App 逐键输入拼音会带出 'l' 这类单字符；它不该去扫全库英文标题
        base = search_all.search('部署')
        noisy = search_all.search('部署 l')
        self.assertEqual(base['count'], noisy['count'])
        self.assertEqual([hit['title'] for group in base['groups'] for hit in group['hits']],
                         [hit['title'] for group in noisy['groups'] for hit in group['hits']])
        # 只剩噪音词时按空查询处理，回空而不是拿一个字母去匹配
        self.assertEqual(search_all.search('l')['count'], 0)

    def test_total_chars_are_capped_per_source(self):
        groups = [
            {'source': source, 'label': search_all.LABELS[source], 'count': 3,
             'hits': [search_all._hit(source, f'{source}{i}', '', '', 'x' * 900, 'ref')
                      for i in range(3)]}
            for source in ('doc', 'memory')
        ]
        fitted, dropped = search_all._fit_total(groups, budget=4000)
        self.assertGreater(dropped, 0)
        for group in fitted:
            self.assertGreaterEqual(len(group['hits']), 1)
            self.assertLessEqual(sum(search_all._hit_chars(hit) for hit in group['hits']), 2000)

    def test_cut_weak_keeps_dense_and_single_hits(self):
        # 源分密集时不砍；只剩一条时也留（弱命中至少回一条，别把整组回空）
        dense = [(score, search_all._hit('doc', str(i), '', '', 'x', 'r', score))
                 for i, score in enumerate((4.0, 3.0, 2.0))]
        self.assertEqual(len(search_all._cut_weak(dense)), 3)
        only = [(0.1, search_all._hit('doc', '唯一', '', '', 'x', 'r', 0.1))]
        self.assertEqual(search_all._cut_weak(only), [only[0][1]])
        # 没有源分的源（组件/技能/接口/工具）不参与截断，整组原样返回
        unscored = [(0, search_all._hit('tool', 'a', '', '', 'x', 'r')),
                    (0, search_all._hit('tool', 'b', '', '', 'x', 'r'))]
        self.assertEqual(len(search_all._cut_weak(unscored)), 2)


if __name__ == '__main__':
    unittest.main()
