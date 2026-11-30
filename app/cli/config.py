"""`flask config check` (F12-a S13): the start-up checks of the current environment, without
starting a server or connecting to the database.

Run it before every restart (`docs/knowledge/ops-runbook.md`): a FAIL here is exactly what
would stop the app. It prints one line per finding, variable NAMES only, never a value:

    OK   SECRET_KEY
    WARN RB_ENV is not set: production assumed
    FAIL TOTP_ENCRYPTION_KEY is not a valid key
    Result: 1 FAIL, 1 WARN (RB_ENV=production)

and exits 1 when there is any FAIL. When the process is `flask config check`, `create_app`
returns `minimal_app()` instead of the real app, so the command works even with an
environment the app would refuse.
"""
import os
import sys

import click
from flask import Flask
from flask.cli import AppGroup

config_cli = AppGroup('config', help='Check the configuration of this environment.')

# Options of the `flask` command that take a value (skipped when reading the command).
_FLASK_VALUE_OPTIONS = ('--app', '-A', '--env-file', '-e')


def is_config_check(argv) -> bool:
    """True when `argv` is `flask [options] config check ...` (the `flask` script or
    `python -m flask`)."""
    if not argv:
        return False
    program = argv[0].replace('\\', '/')
    if os.path.basename(program) != 'flask' and not program.endswith('flask/__main__.py'):
        return False
    words, skip = [], False
    for arg in argv[1:]:
        if skip:
            skip = False
        elif arg in _FLASK_VALUE_OPTIONS:
            skip = True
        elif not arg.startswith('-'):
            words.append(arg)
    return words[:2] == ['config', 'check']


def minimal_app():
    """An app that holds only this command group: no extension, no database, no settings."""
    app = Flask('app', static_folder=None)
    app.cli.add_command(config_cli)
    return app


@config_cli.command('check')
def check():
    """Print the OK / WARN / FAIL findings of the current environment; exit 1 on any FAIL."""
    from flask.helpers import get_debug_flag

    from app import _maybe_load_dotenv
    from config import check_environment

    _maybe_load_dotenv()                     # the same `.env` rule as create_app
    env, findings = check_environment(os.environ, debug=get_debug_flag())
    for finding in findings:
        click.echo(f'{finding.level:<4} {finding.message}')
    fails = sum(f.level == 'FAIL' for f in findings)
    warns = sum(f.level == 'WARN' for f in findings)
    click.echo(f'Result: {fails} FAIL, {warns} WARN (RB_ENV={env})')
    sys.exit(1 if fails else 0)
