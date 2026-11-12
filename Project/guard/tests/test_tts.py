"""整篇朗读合成（guard/tts.py）：纯函数与参数校验，不触发真合成。"""
import unittest

from guard import tts


class CleanTextTest(unittest.TestCase):
    def test_drops_pdf_watermark_and_page_numbers(self):
        raw = ('身正为红 学高为师\n2027 文职人员招录考试\n'
               '1.根据《军人地位和权益保障法》，每年 8 月 1 日为建军节，各\n'
               '级人民政府应当组织庆祝活动。\n'
               '领取更多文职资料+李老师：18392531090\n第 1 页 共 6 页\n')
        out = tts.clean_text(raw)
        self.assertNotIn('领取更多', out)
        self.assertNotIn('第 1 页', out)
        self.assertIn('各级人民政府应当组织庆祝活动', out)   # 折断的行要接回同一句

    def test_keeps_item_order(self):
        units = tts.split_units('第一条，甲。第二条，乙。\n第三条，丙。')
        self.assertEqual(units, ['第一条，甲。', '第二条，乙。', '第三条，丙。'])


class ChunkTest(unittest.TestCase):
    def test_never_splits_a_sentence(self):
        units = ['甲' * 40 + '。', '乙' * 40 + '。', '丙' * 40 + '。']
        chunks = tts.chunk_units(units, 60)
        self.assertEqual(len(chunks), 3)
        for chunk, unit in zip(chunks, units):
            self.assertEqual(chunk, unit)

    def test_packs_small_sentences_until_target(self):
        units = ['甲' * 20 + '。'] * 5
        chunks = tts.chunk_units(units, 100)
        self.assertTrue(all(len(c) <= 100 for c in chunks))
        self.assertEqual(''.join(chunks), ''.join(units))
        self.assertLess(len(chunks), len(units))


class ValidateTest(unittest.TestCase):
    def test_text_required_when_no_path(self):
        with self.assertRaises(ValueError):
            tts.validate({})

    def test_chunk_chars_clamped(self):
        params = tts.validate({'text': '甲。', 'chunkChars': 5})
        self.assertEqual(params['chunkChars'], tts.CHUNK_CHARS_MIN)

    def test_unknown_voice_rejected(self):
        with self.assertRaises(ValueError):
            tts.validate({'text': '甲。', 'voice': 'nobody'})

    def test_out_must_be_audio(self):
        with self.assertRaises(ValueError):
            tts.validate({'text': '甲。', 'out': '/tmp/x.txt'})

    def test_default_out_is_morning_audio(self):
        params = tts.validate({'text': '甲。'})
        self.assertTrue(params['out'].endswith('时政早听.mp3'))


if __name__ == '__main__':
    unittest.main()
