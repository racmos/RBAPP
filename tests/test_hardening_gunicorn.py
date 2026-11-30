"""F12-a S1-S3: `gunicorn.conf.py` and the bind / workers rules (`config.server_settings`)."""
import runpy
from pathlib import Path

import pytest

from config import ConfigError, server_settings

GUNICORN_CONF = str(Path(__file__).resolve().parent.parent / 'gunicorn.conf.py')
MIB = 1024 * 1024
GIB = 1024 * MIB

# Every Gunicorn setting the file must define (S1) and its expected value when fixed.
FIXED = {
    'wsgi_app': 'wsgi:application',
    'timeout': 60,
    'graceful_timeout': 30,
    'max_requests': 1000,
    'max_requests_jitter': 100,
    'preload_app': False,
    'accesslog': None,
    'errorlog': '-',
    'loglevel': 'info',
    'proc_name': 'riftbound',
}


def _load(clean_env, **env):
    for name, value in env.items():
        clean_env.setenv(name, value)
    return runpy.run_path(GUNICORN_CONF)


class TestTheFile:
    def test_fixed_settings(self, clean_env):
        conf = _load(clean_env, RB_WORKERS='3')
        for name, value in FIXED.items():
            assert conf[name] == value, name

    def test_bind_defaults_to_loopback(self, clean_env):
        assert _load(clean_env, RB_WORKERS='3')['bind'] == '127.0.0.1:8000'

    def test_bind_and_workers_come_from_the_environment(self, clean_env):
        conf = _load(clean_env, RB_BIND='0.0.0.0:8000', RB_WORKERS='4')
        assert conf['bind'] == '0.0.0.0:8000'
        assert conf['workers'] == 4

    def test_workers_default_is_the_computed_value(self, clean_env):
        conf = _load(clean_env)
        assert conf['workers'] == server_settings({})['workers']
        assert 1 <= conf['workers'] <= 64

    def test_an_invalid_value_stops_gunicorn_naming_only_the_variable(self, clean_env):
        with pytest.raises(ConfigError) as err:
            _load(clean_env, RB_BIND='not a bind secret-ish')
        assert 'secret-ish' not in str(err.value)
        assert str(err.value).startswith('RB_BIND ')

    def test_gunicorn_accepts_every_setting(self, clean_env):
        from gunicorn.config import Config
        conf = _load(clean_env, RB_WORKERS='3')
        cfg = Config()
        for name in [*FIXED, 'bind', 'workers']:
            cfg.set(name, conf[name])
        assert cfg.workers == 3
        assert cfg.timeout == 60
        assert cfg.bind == ['127.0.0.1:8000']

    def test_it_holds_no_secret_and_reads_only_its_two_variables(self):
        text = Path(GUNICORN_CONF).read_text(encoding='utf-8')
        for word in ('SECRET', 'PASSWORD', 'DATABASE_URL', 'TOTP', 'KEY='):
            assert word not in text

        class Recorder(dict):
            seen = set()

            def get(self, key, default=None):
                self.seen.add(key)
                return super().get(key, default)

            def __getitem__(self, key):
                self.seen.add(key)
                return super().__getitem__(key)

        environ = Recorder(SECRET_KEY='x' * 40)
        server_settings(environ, cpu_count=2, mem_total_bytes=8 * GIB)
        assert environ.seen <= {'RB_BIND', 'RB_WORKERS'}


class TestBind:
    @pytest.mark.parametrize('value', [None, '', '   '])
    def test_unset_or_blank_is_loopback_8000(self, value):
        environ = {} if value is None else {'RB_BIND': value}
        assert server_settings(environ, cpu_count=1, mem_total_bytes=GIB)['bind'] == '127.0.0.1:8000'

    @pytest.mark.parametrize('value', ['0.0.0.0:8000', '127.0.0.1:9000', 'localhost:8000',
                                       '[::1]:8000', 'unix:/run/riftbound/gunicorn.sock',
                                       ' 0.0.0.0:8000 '])
    def test_accepted_values(self, value):
        assert server_settings({'RB_BIND': value}, cpu_count=1,
                               mem_total_bytes=GIB)['bind'] == value.strip()

    @pytest.mark.parametrize('value', ['8000', '0.0.0.0', '0.0.0.0:0', '0.0.0.0:65536',
                                       '0.0.0.0:80a', 'unix:relative.sock', 'a b:80',
                                       'host:80:90', 'http://host:80'])
    def test_refused_values_name_only_the_variable(self, value):
        with pytest.raises(ConfigError) as err:
            server_settings({'RB_BIND': value}, cpu_count=1, mem_total_bytes=GIB)
        assert str(err.value) == 'RB_BIND must be HOST:PORT or unix:/absolute/path'


class TestWorkers:
    @pytest.mark.parametrize('cpus, mem, expected', [
        (2, 8 * GIB, 5),          # 2 x 2 + 1
        (2, 512 * MIB, 1),        # 256 MiB budget -> 1
        (4, 1 * GIB, 3),          # 512 MiB budget -> 3 (< 9)
        (1, None, 3),             # RAM unknown: no cap
        (None, 8 * GIB, 3),       # CPU unknown: 1 CPU
        (16, 64 * GIB, 33),
    ])
    def test_two_per_cpu_plus_one_capped_by_half_the_ram(self, cpus, mem, expected):
        assert server_settings({}, cpu_count=cpus, mem_total_bytes=mem)['workers'] == expected

    @pytest.mark.parametrize('value, expected', [('1', 1), ('3', 3), (' 64 ', 64)])
    def test_rb_workers_wins(self, value, expected):
        assert server_settings({'RB_WORKERS': value}, cpu_count=2,
                               mem_total_bytes=8 * GIB)['workers'] == expected

    @pytest.mark.parametrize('value', ['0', '65', '-1', 'three', '2.5'])
    def test_rb_workers_out_of_range_is_refused(self, value):
        with pytest.raises(ConfigError) as err:
            server_settings({'RB_WORKERS': value}, cpu_count=2, mem_total_bytes=8 * GIB)
        assert str(err.value) == 'RB_WORKERS must be an integer from 1 to 64'
