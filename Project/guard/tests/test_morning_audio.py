"""早听局域网链路：纯解析函数与配置形状钉死（不碰网络）。"""
import logging
import pathlib
import unittest

from guard import config, morning_audio


class TestParseSearchResponse(unittest.TestCase):
    def test_extracts_location(self):
        data = (b'HTTP/1.1 200 OK\r\nCACHE-CONTROL: max-age=1800\r\n'
                b'LOCATION: http://192.168.1.14:9999/uuid.xml\r\nST: xxx\r\n\r\n')
        self.assertEqual(morning_audio.parse_search_response(data),
                         'http://192.168.1.14:9999/uuid.xml')

    def test_case_insensitive_and_missing(self):
        data = b'HTTP/1.1 200 OK\r\nlocation: http://a/b.xml\r\n\r\n'
        self.assertEqual(morning_audio.parse_search_response(data), 'http://a/b.xml')
        self.assertEqual(morning_audio.parse_search_response(b'HTTP/1.1 200 OK\r\n\r\n'), '')


class TestConfigShape(unittest.TestCase):
    def test_lan_dlna_replaced_bluetooth(self):
        # 2026-11-07 定案：整轨落 ~/AI/output/（输出目录不被临时清理兜底清掉），文件固定名"时政早听.mp3"
        self.assertEqual(config.MORNING_AUDIO_FILE, str(pathlib.Path.home() / 'AI' / 'output' / '时政早听.mp3'))
        self.assertEqual(config.MORNING_AUDIO_DLNA_UDN,
                         '2f7027b9-2ba7-406c-add2-a11fbb47cc32')
        for gone in ('MORNING_AUDIO_BT_ADDR', 'MORNING_AUDIO_BT_DEVICE', 'BLUEUTIL_BIN'):
            self.assertFalse(hasattr(config, gone), f'{gone} 应随蓝牙链路一起删除')

    def test_play_once_missing_file_is_honest(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            orig = config.MORNING_AUDIO_FILE
            try:
                config.MORNING_AUDIO_FILE = f'{d}/不存在.mp3'
                r = morning_audio.play_once()
            finally:
                config.MORNING_AUDIO_FILE = orig
        self.assertFalse(r['ok'])
        self.assertIn('不存在', r['result'])


class TestSingleFileHandler(unittest.TestCase):
    """本地服务把整份文件写给音箱，写完后置位 served（后台据此关服务）。"""

    def test_serves_whole_file_and_marks_served(self):
        import http.server, os, tempfile, threading, urllib.request
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'a.mp3')
            with open(path, 'wb') as f:
                f.write(b'x' * 5000)
            morning_audio._SingleFileHandler.file_path = path
            morning_audio._SingleFileHandler.served = threading.Event()
            srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0),
                                                  morning_audio._SingleFileHandler)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                port = srv.server_address[1]
                body = urllib.request.urlopen(
                    f'http://127.0.0.1:{port}/morning.mp3', timeout=5).read()
            finally:
                srv.shutdown()
        self.assertEqual(len(body), 5000)
        self.assertTrue(morning_audio._SingleFileHandler.served.is_set())


class TestPlayOncePush(unittest.TestCase):
    def _patch(self, push_ok=True, ip='192.168.1.65'):
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = f'{tmp.name}/a.mp3'
        open(path, 'wb').write(b'x')
        orig = (config.MORNING_AUDIO_FILE, morning_audio._lan_ip,
                morning_audio._push_to_speaker, morning_audio.subprocess)
        pushed = []

        def fake_push(audio, lan_ip, logger):
            pushed.append((audio, lan_ip))
            return push_ok

        def fake_popen(*a, **kw):
            pushed.append('afplay')

        class _Sub:
            Popen = staticmethod(fake_popen)
            DEVNULL = None

        config.MORNING_AUDIO_FILE = path
        morning_audio._lan_ip = lambda: ip
        morning_audio._push_to_speaker = fake_push
        morning_audio.subprocess = _Sub
        self.addCleanup(lambda: setattr(config, 'MORNING_AUDIO_FILE', orig[0]))
        self.addCleanup(lambda: setattr(morning_audio, '_lan_ip', orig[1]))
        self.addCleanup(lambda: setattr(morning_audio, '_push_to_speaker', orig[2]))
        self.addCleanup(lambda: setattr(morning_audio, 'subprocess', orig[3]))
        return pushed

    def test_push_only_no_local_playback(self):
        pushed = self._patch()
        r = morning_audio.play_once()
        self.assertTrue(r['ok'])
        self.assertIn('播完自动退出投播', r['result'])
        self.assertEqual(len(pushed), 1)
        self.assertNotIn('afplay', pushed[0])

    def test_falls_back_to_mac_speaker_when_push_fails(self):
        pushed = self._patch(push_ok=False)
        r = morning_audio.play_once()
        self.assertTrue(r['ok'])
        self.assertIn('Mac 扬声器', r['result'])
        self.assertIn('afplay', pushed)

    def test_no_lan_ip_goes_straight_to_speaker(self):
        pushed = self._patch(ip='')
        r = morning_audio.play_once()
        self.assertTrue(r['ok'])
        self.assertIn('afplay', pushed)


class TestAudioDuration(unittest.TestCase):
    """时长解析：用真 wav + 真 afinfo（离线、秒级），拿不到时如实回 0。"""

    def test_afinfo_parses_duration(self):
        import tempfile
        import wave
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / 'a.wav'
            with wave.open(str(p), 'wb') as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(8000)
                w.writeframes(b'\x00\x00' * 8000)  # 整 1.0 秒
            dur = morning_audio._audio_duration(p)
        self.assertAlmostEqual(dur, 1.0, delta=0.1)

    def test_bad_file_returns_zero(self):
        self.assertEqual(morning_audio._audio_duration('/nonexistent/x.mp3'), 0.0)


class _PendingFileCase(unittest.TestCase):
    """把补 Stop 的落盘记录指到临时目录：测试绝不能碰真 state 里的记录。"""

    def setUp(self):
        import tempfile
        from unittest import mock
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pending = pathlib.Path(tmp.name) / 'morning-stop.json'
        patch = mock.patch.object(morning_audio, 'STOP_PENDING_FILE', self.pending)
        patch.start()
        self.addCleanup(patch.stop)
        orig = morning_audio._latest_stop_due[0]
        morning_audio._latest_stop_due[0] = 0.0
        self.addCleanup(morning_audio._latest_stop_due.__setitem__, 0, orig)


class TestDelayedStop(_PendingFileCase):
    """播完后补 Stop：延时由时长+余量决定，到点只发一次 Stop。"""

    def test_stop_later_evicts_session(self):
        """到点不只是 Stop（那等于暂停），要用空 URI 把挂着的当前项顶掉再收尾停一次。"""
        from unittest import mock
        with mock.patch.object(morning_audio, 'discover_speaker',
                               return_value='http://192.168.1.14:9999/ctrl') as d, \
                mock.patch.object(morning_audio, 'soap_call',
                                  return_value=(True, '')) as sc:
            morning_audio._stop_later(0.01, logging.getLogger('test'))
        d.assert_called_once()
        self.assertEqual(sc.call_count, 3)
        self.assertIn('Stop', sc.call_args[0][1])
        self.assertEqual(sc.call_args_list[1][0][1], 'SetAVTransportURI')
        self.assertIn('<CurrentURI></CurrentURI>', sc.call_args_list[1][0][2])

    def test_stop_later_partial_delivery_keeps_pending(self):
        """三发里有一发没送达就不算退出成功：记录不销，到点还会重试。"""
        from unittest import mock
        morning_audio._write_pending(0.0, '/tmp/a.mp3')
        with mock.patch.object(morning_audio, 'discover_speaker', return_value='c'), \
                mock.patch.object(morning_audio, 'soap_call',
                                  side_effect=[(True, ''), (False, 'boom'), (True, '')]), \
                mock.patch.object(morning_audio, 'STOP_RETRY_S', 0.01), \
                mock.patch.object(morning_audio, 'STOP_MAX_LATE_S', 0.03):
            morning_audio._stop_later(0.0, logging.getLogger('test'))
        self.assertTrue(self.pending.exists())

    def test_stop_later_clears_pending_when_delivered(self):
        from unittest import mock
        morning_audio._write_pending(0.0, '/tmp/a.mp3')
        self.assertTrue(self.pending.exists())
        with mock.patch.object(morning_audio, 'discover_speaker', return_value='c'), \
                mock.patch.object(morning_audio, 'soap_call', return_value=(True, '')):
            morning_audio._stop_later(0.01, logging.getLogger('test'))
        self.assertFalse(self.pending.exists())

    def test_stop_later_retries_and_keeps_pending(self):
        """音箱刚好不在线：到点没送达就重试、记录不销，守护重启后还能补。"""
        from unittest import mock
        morning_audio._write_pending(0.0, '/tmp/a.mp3')
        with mock.patch.object(morning_audio, 'discover_speaker', return_value='') as d, \
                mock.patch.object(morning_audio, 'soap_call') as sc, \
                mock.patch.object(morning_audio, 'STOP_RETRY_S', 0.01), \
                mock.patch.object(morning_audio, 'STOP_MAX_LATE_S', 0.05):
            morning_audio._stop_later(0.0, logging.getLogger('test'))
        self.assertGreater(d.call_count, 1)
        sc.assert_not_called()
        self.assertTrue(self.pending.exists())

    def test_stop_later_survives_discovery_error(self):
        """SSDP 抛异常（本机没局域网 IP 时真会抛）不能把线程带走。"""
        from unittest import mock
        morning_audio._write_pending(0.0, '/tmp/a.mp3')
        with mock.patch.object(morning_audio, 'discover_speaker', side_effect=OSError('no route')), \
                mock.patch.object(morning_audio, 'STOP_RETRY_S', 0.01), \
                mock.patch.object(morning_audio, 'STOP_MAX_LATE_S', 0.05):
            morning_audio._stop_later(0.0, logging.getLogger('test'))
        self.assertTrue(self.pending.exists())

    def test_newer_playback_supersedes_pending_stop(self):
        """播完前又推了一次：旧线程到点要让位，不能把新的播放掐掉。"""
        from unittest import mock
        morning_audio._latest_stop_due[0] = 10_000_000_000.0  # 未来还排着一次
        with mock.patch.object(morning_audio, 'discover_speaker') as d, \
                mock.patch.object(morning_audio, 'soap_call') as sc:
            morning_audio._stop_later(0.01, logging.getLogger('test'))
        d.assert_not_called()
        sc.assert_not_called()


class TestPendingStop(_PendingFileCase):
    """补 Stop 时刻落盘 + 守护启动补齐：进程重启不该让音箱挂一整天。"""

    def test_write_read_clear(self):
        morning_audio._write_pending(1234.5, '/tmp/a.mp3')
        self.assertEqual(morning_audio._read_pending(), (1234.5, '/tmp/a.mp3'))
        morning_audio._clear_pending()
        self.assertEqual(morning_audio._read_pending(), (0.0, ''))

    def test_read_tolerates_broken_file(self):
        self.pending.write_text('{ 坏文件', encoding='utf-8')
        self.assertEqual(morning_audio._read_pending(), (0.0, ''))

    def test_push_records_pending_and_schedules_stop(self):
        import os
        import tempfile
        import time
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            audio = os.path.join(d, 'a.mp3')
            open(audio, 'wb').write(b'x')
            delays = []

            def fake_stop_later(delay_s, logger, **kw):
                delays.append(delay_s)

            before = time.time()
            with mock.patch.object(morning_audio, '_audio_duration', return_value=10.0), \
                    mock.patch.object(morning_audio, 'discover_speaker',
                                      return_value='http://192.168.1.14:9999/ctrl'), \
                    mock.patch.object(morning_audio, 'soap_call', return_value=(True, '')), \
                    mock.patch.object(morning_audio, 'STOP_LAG_S', 20.0), \
                    mock.patch.object(morning_audio, '_stop_later', fake_stop_later):
                ok = morning_audio._push_to_speaker(audio, '192.168.1.65',
                                                    logging.getLogger('test'))
                for _ in range(100):  # 补 Stop 在后台线程里安排，等它落进记录
                    if delays:
                        break
                    time.sleep(0.02)
        self.assertTrue(ok)
        self.assertEqual(delays, [30.0])  # 时长 10 + 余量 20
        due, got_audio = morning_audio._read_pending()
        self.assertEqual(got_audio, audio)
        self.assertGreater(due, before)

    def test_resume_ignores_when_nothing_pending(self):
        self.assertFalse(morning_audio.resume_pending_stop(logging.getLogger('test')))

    def test_resume_fires_overdue_pending(self):
        import time
        from unittest import mock
        morning_audio._write_pending(time.time() - 30, '/tmp/a.mp3')
        with mock.patch.object(morning_audio, '_stop_later') as sl:
            self.assertTrue(morning_audio.resume_pending_stop(logging.getLogger('test')))
        self.assertEqual(sl.call_args[0][0], 0.0)  # 已经过点：立刻补发

    def test_resume_waits_for_future_pending(self):
        import time
        from unittest import mock
        morning_audio._write_pending(time.time() + 40, '/tmp/a.mp3')
        with mock.patch.object(morning_audio, '_stop_later') as sl:
            self.assertTrue(morning_audio.resume_pending_stop(logging.getLogger('test')))
        self.assertLess(sl.call_args[0][0], 40.0)

    def test_resume_drops_stale_pending(self):
        """过期太久就不再补：那条播放早就结束了，贸然 Stop 会掐掉用户正在听的东西。"""
        import time
        from unittest import mock
        morning_audio._write_pending(time.time() - morning_audio.STOP_MAX_LATE_S - 60, '/tmp/a.mp3')
        with mock.patch.object(morning_audio, '_stop_later') as sl:
            self.assertFalse(morning_audio.resume_pending_stop(logging.getLogger('test')))
        sl.assert_not_called()
        self.assertFalse(self.pending.exists())

    def test_manual_stop_clears_pending(self):
        """手动停止送达后不该再留一条补 Stop。"""
        import time
        from unittest import mock
        morning_audio._write_pending(time.time() + 300, '/tmp/a.mp3')
        with mock.patch.object(morning_audio, '_run', return_value=(False, '')), \
                mock.patch.object(morning_audio, '_lan_ip', return_value='192.168.1.65'), \
                mock.patch.object(morning_audio, 'discover_speaker', return_value='c'), \
                mock.patch.object(morning_audio, 'soap_call', return_value=(True, '')):
            r = morning_audio.stop_playback()
        self.assertIn('已通知音箱退出投播', r['result'])
        self.assertFalse(self.pending.exists())

    def test_manual_stop_failure_keeps_pending(self):
        import time
        from unittest import mock
        morning_audio._write_pending(time.time() + 300, '/tmp/a.mp3')
        with mock.patch.object(morning_audio, '_run', return_value=(False, '')), \
                mock.patch.object(morning_audio, '_lan_ip', return_value='192.168.1.65'), \
                mock.patch.object(morning_audio, 'discover_speaker', return_value='c'), \
                mock.patch.object(morning_audio, 'soap_call', return_value=(False, 'boom')):
            r = morning_audio.stop_playback()
        self.assertIn('退出投播失败', r['result'])
        self.assertTrue(self.pending.exists())

    def test_manual_stop_survives_discovery_oserror(self):
        """局域网探测抛 OSError（launchd 会话里偶发 EHOSTUNREACH）也要回 ok，不能 500。"""
        from unittest import mock
        with mock.patch.object(morning_audio, '_run', return_value=(False, '')), \
                mock.patch.object(morning_audio, '_lan_ip', return_value='192.168.1.65'), \
                mock.patch.object(morning_audio, 'discover_speaker',
                                  side_effect=OSError(65, 'No route to host')):
            r = morning_audio.stop_playback()
        self.assertTrue(r['ok'])
        self.assertIn('局域网探测失败', r['result'])
        self.assertNotIn('局域网未发现音箱', r['result'])


if __name__ == '__main__':
    unittest.main()
