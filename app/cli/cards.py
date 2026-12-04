"""`flask cards ...`: card data tools from the server shell (F13-i).

`flask cards reference refresh [--source dotgg|piltover|all] [--dry-run]` fetches the two
reference sources and writes their snapshots under REFERENCE_DIR (G3; the weekly timer
`docs/systemd/riftbound-reference-refresh.*` runs it). One line per source; exit 0 when at
least one source was read (written, or only read with --dry-run), exit 1 when every selected
source failed (each failing source keeps its previous snapshot).

`flask cards reference status` prints each snapshot's date, cards and age, `STALE` when it
is older than 30 days, or `missing`. No network. Runbook: docs/knowledge/ops-runbook.md ->
"Reference snapshots (F13-i G3)".

`flask cards audit [--set S] [--field F ...]` (G4) compares the stored catalog with both
snapshots, as the Riot sync does (`card_reference_check`): one line per difference
`SET-ID field ours -> reference` for each field where both snapshots agree on another value, then
a summary line; copies (`*X` sets, PLAT) are skipped. Exit 0 with no difference, 1 with any, 2
when a snapshot is missing or unreadable or the set is unknown. Read only, no network. Runbook:
docs/knowledge/ops-runbook.md -> "Reference cross-check (F13-i G4)".
"""
import click
from flask.cli import AppGroup

from app import db
from app.models.card import RbCard
from app.models.set import RbSet
from app.services import card_reference, card_reference_check as check
from app.services.card_sanity import card_label
from app.services.riot_sync import card_number

cards_cli = AppGroup('cards', help='Card data tools (reference snapshots, audit).')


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


def _plural(count: int, one: str, many: str) -> str:
    return f'{count} {one if count == 1 else many}'


def _shown(value) -> str:
    return '(empty)' if value is None or value == '' else str(value)


@cards_cli.command('audit')
@click.option('--set', 'set_id', help='Only this set (its code).')
@click.option('--field', 'fields', multiple=True, type=click.Choice(check.FIELDS),
              help='Only this field (repeat for more). Default: every compared field.')
def audit(set_id, fields):
    """Compare the catalog with both reference snapshots (read only, no network)."""
    snapshots = {name: card_reference.load_snapshot(name) for name in card_reference.SOURCES}
    for name, snap in snapshots.items():
        if snap is None:
            click.echo(f'Cannot audit: the {name} snapshot is missing or unreadable. '
                       'Run `flask cards reference refresh` first.', err=True)
            raise SystemExit(2)
    for name, snap in snapshots.items():
        if snap.stale:
            click.echo(f'WARNING: the {name} snapshot is {snap.age_days} days old (stale).',
                       err=True)
    query = db.session.query(RbCard.rbcar_rbset_id, RbCard.rbcar_id,
                             *(getattr(RbCard, check.COLUMNS[name]) for name in check.FIELDS))
    if set_id:
        set_id = set_id.strip().upper()
        if db.session.get(RbSet, set_id) is None:
            click.echo(f'Unknown set: {set_id}', err=True)
            raise SystemExit(2)
        query = query.filter(RbCard.rbcar_rbset_id == set_id)
    rows = sorted(query.all(), key=lambda row: (
        row[0], card_number(row[1]) is None, card_number(row[1]) or 0, row[1]))
    refs = check.References.of(snapshots)
    fields = fields or check.FIELDS
    differences, cards, checked, missing, disagree, copies = 0, 0, 0, 0, 0, 0
    for row in rows:
        if check.is_copy(row[0]):
            copies += 1
            continue
        lookup = refs.lookup(row[0], row[1])
        if lookup.status != 'both':
            missing += 1
            continue
        checked += 1
        disagree += sum(1 for name in lookup.disagree if name in fields)
        values = {'set': row[0], 'id': row[1], **dict(zip(check.FIELDS, row[2:]))}
        found = check.disagreements(values, refs, fields)
        for name, ours, theirs in found:
            click.echo(f'{card_label(row[0], row[1])} {name} {_shown(ours)} -> {_shown(theirs)}')
        differences += len(found)
        cards += bool(found)
    counts = (f'{_plural(checked, "card", "cards")} checked, {missing} not in both snapshots, '
              f'{_plural(disagree, "field", "fields")} the snapshots disagree on, '
              f'{_plural(copies, "copy", "copies")} skipped')
    if not differences:
        click.echo(f'No differences ({counts}).')
        return
    click.echo(f'{_plural(differences, "difference", "differences")} in '
               f'{_plural(cards, "card", "cards")} ({counts}).')
    raise SystemExit(1)
