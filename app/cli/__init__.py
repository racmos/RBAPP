"""Flask CLI command groups: `flask schema ...`, `flask users ...`, `flask jobs ...`,
`flask bans ...`, `flask images ...`, `flask riot ...`, `flask sessions ...`,
`flask reset ...`, `flask config ...` and `flask cards ...`."""


def register_cli(app):
    """Attach the project's command groups to `app.cli`."""
    from app.cli.schema import schema_cli
    app.cli.add_command(schema_cli)
    from app.cli.users import users_cli
    app.cli.add_command(users_cli)
    from app.cli.jobs import jobs_cli
    app.cli.add_command(jobs_cli)
    from app.cli.bans import bans_cli
    app.cli.add_command(bans_cli)
    from app.cli.images import images_cli
    app.cli.add_command(images_cli)
    from app.cli.riot import riot_cli
    app.cli.add_command(riot_cli)
    from app.cli.sessions import sessions_cli
    app.cli.add_command(sessions_cli)
    from app.cli.reset import reset_cli
    app.cli.add_command(reset_cli)
    from app.cli.config import config_cli
    app.cli.add_command(config_cli)
    from app.cli.cards import cards_cli
    app.cli.add_command(cards_cli)
