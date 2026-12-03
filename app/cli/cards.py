"""`flask cards ...`: card data tools from the server shell (F13-i).

`flask cards reference refresh [--source dotgg|piltover|all] [--dry-run]` fetches the two
reference sources and writes their snapshots under REFERENCE_DIR (G3; the weekly timer
`docs/systemd/riftbound-reference-refresh.*` runs it). One line per source; exit 0 when at
least one source was read (written, or only read with --dry-run), exit 1 when every selected
source failed (each failing source keeps its previous snapshot).

`flask cards reference status` prints each snapshot's date, cards and age, `STALE` when it
is older than 30 days, or `missing`. No network. Runbook: docs/knowledge/ops-runbook.md ->
"Reference snapshots (F13-i G3)".
"""
import click
from flask.cli import AppGroup

from app.services import card_reference

cards_cli = AppGroup('cards', help='Card data tools (reference snapshots).')


@cards_cli.group('reference')
def reference_cli():
    """Reference snapshots of two independent card databases (F13-i G3)."""


def _dropped(fetched) -> str:
    total = sum(fetched.dropped.values())
    if not total:
        return '0 dropped'
    reasons = ', '.join(f'{reason} {count}' for reason, count in sorted(fetched.dropped.items()))
    return f'{total} dropped ({reasons})'


@reference_cli.command('refresh')
@click.option('--source', 'source', type=click.Choice(['dotgg', 'piltover', 'all']),
              default='all', show_default=True, help='Which source to refresh.')
@click.option('--dry-run', is_flag=True, help='Fetch and read; write nothing.')
def refresh(source, dry_run):
    """Fetch the reference sources and write their snapshots."""
    names = card_reference.SOURCES if source == 'all' else (source,)
    outcomes = card_reference.refresh(names, dry_run=dry_run)
    for outcome in outcomes:
        if outcome.ok:
            fetched = outcome.fetched
            parts = [f'{len(fetched.cards)} cards, {_dropped(fetched)}']
            if fetched.note:
                parts.append(fetched.note)
            parts.append('dry run, nothing written' if dry_run
                         else f'written to {outcome.path}')
            click.echo(f'{outcome.source}: ' + '; '.join(parts))
        else:
            kept = (f'The previous snapshot is kept (fetched {outcome.previous.fetched_at_iso}).'
                    if outcome.previous else 'No previous snapshot.')
            click.echo(f'{outcome.source}: FAILED: {outcome.error}. {kept}')
    if not any(outcome.ok for outcome in outcomes):
        raise SystemExit(1)


@reference_cli.command('status')
def status():
    """Show each snapshot's date, size and age (no network)."""
    for name in card_reference.SOURCES:
        snap = card_reference.load_snapshot(name)
        if snap is None:
            click.echo(f'{name}: missing')
            continue
        line = (f'{name}: fetched {snap.fetched_at_iso}, {snap.count} cards, '
                f'{snap.age_days} days old')
        click.echo(line + (', STALE' if snap.stale else ''))
