import ctypes
import io
import os
from unittest.mock import Mock, patch

import alerts
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RULES = json.loads((ROOT / 'rules.json').read_text())
HEADER = "date,host,used_gb,total_gb,inode_pct\n"


def run(*options, rows=None, rules=None):
    with tempfile.TemporaryDirectory() as folder:
        csv = Path(folder, 'usage.csv')
        config = Path(folder, 'rules.json')
        csv.write_text(HEADER + rows if rows is not None else (ROOT / 'disk_usage.csv').read_text())
        config.write_text(json.dumps(RULES if rules is None else rules))
        return subprocess.run([sys.executable, ROOT / 'alerts.py', csv, config, *options],
                              capture_output=True, text=True, check=True)


def series(number, values, **changes):
    rule = dict(RULES[number - 1], host='h', **changes)
    rows = ''.join(f'2026-01-{day:02},h,{used},100,50\n'
                   for day, used in enumerate(values, 1) if used is not None)
    return run(rows=rows, rules=[rule]).stdout.splitlines()


class MonitorTests(unittest.TestCase):
    def test_strict_reset_and_exact_threshold(self):
        lines = series(1, [85, 82, 85, 81.99, 85])
        self.assertEqual([line[:10] for line in lines], ['2026-01-01', '2026-01-05'])

    def test_streak_fires_once_then_restarts(self):
        lines = series(2, [0, 10, 20, 30, 29, 39, 49], min_delta_gb=10)
        self.assertEqual([line[:10] for line in lines], ['2026-01-03', '2026-01-07'])

    def test_missing_day_breaks_streak(self):
        self.assertEqual(series(2, [0, 40, None, 80]), [])

    def test_decimal_boundary(self):
        self.assertEqual(len(series(2, [0.1, 0.2, 0.3], min_delta_gb=0.1)), 1)

    def test_calendar_span_and_ceiling(self):
        # 40 GB in 4 days, 35 GB left. 3.5 days rounds up to 4.
        self.assertEqual(series(3, [25, None, 45, None, 65], lookback_days=2),
                         ['2026-01-05 3 h days_to_full <= 5d (4d)'])

    def test_full_window_required(self):
        self.assertEqual(series(3, [1, 30, 60, 99]), [])

    def test_exact_limit_and_rearm(self):
        lines = series(3, [40, 50, 60, 61, 71], lookback_days=1)
        self.assertEqual([line[:10] for line in lines], ['2026-01-02', '2026-01-05'])

    def test_no_positive_growth(self):
        self.assertEqual(series(3, [99, 99, 98], lookback_days=1), [])

    def test_fractional_limit_before_rounding(self):
        self.assertEqual(len(series(3, [55, 65], lookback_days=1, max_days_left=3.5)), 1)
        self.assertEqual(series(3, [55, 65], lookback_days=1, max_days_left=3.49), [])

    def test_inode_requires_previous_below_even_across_gap(self):
        lines = series(4, [20, 30, None, 25, 20, 30, 24])
        self.assertEqual([line[:10] for line in lines], ['2026-01-04', '2026-01-07'])

    def test_unordered_dates_and_numeric_ids(self):
        rules = [dict(RULES[0], id=i, host=h) for i, h in [('10','a'), ('2','b'), ('9','c')]]
        rows = '2026-01-02,a,90,100,0\n2026-01-01,c,90,100,0\n2026-01-02,b,90,100,0\n2026-01-01,a,10,100,0\n'
        self.assertEqual([s.split()[1] for s in run(rows=rows, rules=rules).stdout.splitlines()],
                         ['9', '2', '10'])

    def test_bad_rows_and_duplicates(self):
        rows = ''.join(f'2026-01-{i:02},db-prod-01,{v}\n' for i, v in enumerate(
            ['90,0,1', '90,100,101', 'NaN,100,2', '101,100,1', '90,100,1'], 1))
        result = run(rows=rows + '2026-01-05,db-prod-01,89,100,2\nbad,row\n')
        self.assertEqual(result.stdout, '')
        self.assertGreaterEqual(result.stderr.lower().count('warning'), 6)

    def test_threshold_label_keeps_precision(self):
        lines = series(1, [86.5, 88], threshold_pct=86.500000001)
        self.assertEqual(lines, ['2026-01-02 1 h utilization_pct >= 86.500000001%'])

    def test_duplicate_does_not_hide_other_host(self):
        rows = '2026-01-01,a,99,100,0\n2026-01-01,b,90,100,0\n2026-01-01,a,95,100,0\n'
        rules = [dict(RULES[0], host=h, id=i) for i, h in enumerate('ab')]
        result = run(rows=rows, rules=rules)
        self.assertEqual(result.stdout, '2026-01-01 1 b utilization_pct >= 85%\n')
        self.assertIn('duplicate', result.stderr)

    def test_flat_day_rearms_forecast(self):
        lines = series(3, [70, 80, 80, 90], lookback_days=1)
        self.assertEqual([line[:10] for line in lines], ['2026-01-02', '2026-01-04'])

    def test_terminal_red_and_reset(self):
        for options in ([], ['--explain']):
            plain = run(*options).stdout.splitlines()
            output = io.StringIO()
            output.isatty = lambda: True
            args = ['alerts.py', str(ROOT/'disk_usage.csv'), str(ROOT/'rules.json'), *options]
            with patch.object(sys, 'argv', args), patch.object(sys, 'stdout', output), \
                    patch.object(alerts, 'use_color', return_value=True):
                alerts.main()
            expected = [line if line.startswith('  ') else f'\033[1;31m{line}\033[0m'
                        for line in plain]
            self.assertEqual(output.getvalue().splitlines(), expected)

    def test_windows_console_mode(self):
        api = Mock()
        def get_mode(handle, mode):
            mode._obj.value = 8
            return 1
        api.kernel32.GetConsoleMode.side_effect = get_mode
        runtime = Mock()
        runtime.get_osfhandle.return_value = 42
        with patch.dict(os.environ, {'TERM':'xterm'}, clear=True), \
                patch.dict(sys.modules, {'msvcrt':runtime}), \
                patch.object(ctypes, 'windll', api, create=True), \
                patch.object(sys, 'stdout', Mock()), patch.object(os, 'name', 'nt'):
            self.assertTrue(alerts.use_color())
            self.assertEqual(api.kernel32.SetConsoleMode.call_args.args[1], 13)
            api.kernel32.SetConsoleMode.return_value = 0
            self.assertFalse(alerts.use_color())

    def test_file_redirection(self):
        env = dict(os.environ, TERM='xterm')
        env.pop('NO_COLOR', None)
        for options in ([], ['--explain']):
            with tempfile.TemporaryFile() as output:
                subprocess.run([sys.executable, 'alerts.py', 'disk_usage.csv', 'rules.json', *options],
                               cwd=ROOT, stdout=output, check=True,
                               env=env)
                output.seek(0)
                data = output.read()
                self.assertNotIn(b'\x1b', data)
                self.assertEqual(data.count(b'ALERT: '), 4 if options else 0)

    def test_silent_when_no_alert(self):
        for options in ([], ['--explain']):
            self.assertEqual(run(*options, rows='2026-01-01,db-prod-01,1,100,5\n').stdout, '')

    def test_example_and_explain(self):
        expected = ['2026-09-03 1 db-prod-01 utilization_pct >= 85%',
                    '2026-09-05 2 app-node-02 daily_growth_gb >= 40GB (2d)',
                    '2026-09-06 3 db-prod-01 days_to_full <= 5d (4d)',
                    '2026-09-08 4 app-node-02 inode_divergence >= 25%']
        self.assertEqual(run().stdout.splitlines(), expected)
        detail = run('--explain').stdout.splitlines()
        self.assertEqual(detail[::2], ['ALERT: ' + line for line in expected])
        for line, value in zip(detail[1::2], ['86.5%', '310', '32', '95']):
            self.assertIn(value, line)



class TraceTests(unittest.TestCase):
    def trace(self, number, values, **changes):
        rule = dict(RULES[number - 1], host='h', **changes)
        rows = ''.join(f'2026-01-{day:02},h,{used},100,50\n'
                       for day, used in enumerate(values, 1) if used is not None)
        return run('--trace', 'h', rows=rows, rules=[rule]).stdout

    def test_hysteresis_boundary(self):
        out = self.trace(1, [85, 82, 81, 85])
        self.assertIn('SUPPRESSED: 82% remains active until below 82%', out)
        self.assertIn('RESET: 81% < 82%', out)
        self.assertEqual(out.count('ALERT:'), 2)

    def test_growth_streak_and_gap(self):
        out = self.trace(2, [0, 10, 20, 30, None, 50, 55], min_delta_gb=10)
        self.assertIn('streak 1/2', out)
        self.assertIn('SUPPRESSED: Streak already triggered', out)
        self.assertIn('RESET: 2 days between readings', out)
        self.assertIn('BELOW: 5 GB < 10 GB', out)

    def test_forecast_states(self):
        out = self.trace(3, [40, 50, 60, 60, 61], lookback_days=1)
        self.assertIn('WAITING: 1/2 readings', out)
        self.assertIn('SUPPRESSED: Still within limit', out)
        self.assertIn('RESET: Growth 0 GB/day', out)
        self.assertIn('CLEAR: 39 days > 5 days', out)

    def test_inode_crossing(self):
        out = self.trace(4, [20, 25, 40, 25])
        self.assertIn('no previous reading', out)
        self.assertIn('SUPPRESSED: Previous gap 30', out)
        self.assertIn('RESET: Gap 10 < 25', out)
        self.assertEqual(out.count('ALERT:'), 1)

    def test_host_filter_and_explain(self):
        out = run('--trace', 'db-prod-01', '--explain').stdout
        self.assertNotIn('app-node-02', out)
        self.assertIn('865 / 1000', out)
        lines = [s for s in out.splitlines() if not s.startswith('  ')]
        self.assertEqual(len(lines), 10)
        self.assertEqual([s.replace('ALERT: ', '').split()[1] for s in lines], ['1','3']*5)


if __name__ == '__main__':
    unittest.main()
