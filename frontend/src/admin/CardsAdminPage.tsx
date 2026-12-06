import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { useSearchParams } from 'react-router';
import { useSearchNavigation } from '@/catalog';
import { ApiError } from '@/api/errors';
import {
  createAdminCard,
  deleteAdminCard,
  listAdminCardCopies,
  listAdminCards,
  listAdminSets,
  patchAdminCard,
  type AdminCard,
} from '@/api/endpoints';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { ConfirmDialog } from '@/components/ui/ConfirmDialog';
import { EmptyState } from '@/components/ui/EmptyState';
import { ErrorState } from '@/components/ui/ErrorState';
import { Icon } from '@/components/ui/Icon';
import { Input } from '@/components/ui/Input';
import { Modal } from '@/components/ui/Modal';
import { PageHeader } from '@/components/ui/PageHeader';
import { Pagination } from '@/components/ui/Pagination';
import { Select } from '@/components/ui/Select';
import { Sheet } from '@/components/ui/Sheet';
import { Skeleton } from '@/components/ui/Skeleton';
import { Switch } from '@/components/ui/Switch';
import { pushToast } from '@/components/ui/toastStore';
import { translateError } from '@/i18n';
import { useDocumentTitle } from '@/i18n';
import { up } from '@/lib/breakpoints';
import { sortSetsNewestFirst } from '@/lib/sets';
import { useMediaQuery } from '@/lib/useMediaQuery';
import { useOnline } from '@/lib/useOnline';
import { CardEditor, cardFieldErrors, cardInput, type CardForm } from './CardEditor';
import { CopiesDialog } from './CopiesDialog';
import { changedFields, copiesOutcome, copyOffers, isCopySet, type CopyOffer } from './copyOffers';
import { TableScroll } from '@/components/ui/TableScroll';
import styles from './CardsAdminPage.module.css';

const RARITIES = ['Common', 'Uncommon', 'Rare', 'Epic', 'Showcase'];

type EditorTarget = { mode: 'create' } | { mode: 'edit'; card: AdminCard };

/** The copies offer after a fix of a base card (F13-i G5). */
type CopiesOffer = { base: AdminCard; offers: CopyOffer[] };

/**
 * Cards admin (F13-f S7, S8): filters in the URL, table or list; the editor is a side dialog
 * below 1600 px and a column next to the table from 1600 px (owner feedback S20).
 */
export function CardsAdminPage() {
  const { t, i18n } = useTranslation('admin');
  const { t: common } = useTranslation('common');
  const offline = !useOnline();
  const desktop = useMediaQuery(up('lg'));
  const wide = useMediaQuery(up('2xl'));
  const queryClient = useQueryClient();
  const [params] = useSearchParams();
  // latest search asked for, not the rendered one: quick changes in a row must all stay (L6)
  const { setSearchParams: setParams } = useSearchNavigation();
  const [search, setSearch] = useState(params.get('q') ?? '');
  const [editor, setEditor] = useState<EditorTarget | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Partial<Record<string, string>>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<AdminCard | null>(null);
  const [copies, setCopies] = useState<CopiesOffer | null>(null);
  useDocumentTitle(t('cards.title'));

  useEffect(() => {
    const timer = setTimeout(() => {
      setParams(
        (previous) => {
          const next = new URLSearchParams(previous);
          if (search) next.set('q', search);
          else next.delete('q');
          next.delete('page');
          // Skip no-op navigations: they remount and drop element handles.
          if (next.toString() === previous.toString()) return previous;
          return next;
        },
        { replace: true },
      );
    }, 300);
    return () => clearTimeout(timer);
  }, [search, setParams]);

  const query = useQuery({
    queryKey: ['admin', 'cards', params.toString()],
    queryFn: ({ signal }) => {
      const queryParams: Record<string, string | string[]> = {};
      for (const [key, value] of params.entries()) {
        const current = queryParams[key];
        if (current === undefined) queryParams[key] = value;
        else if (Array.isArray(current)) current.push(value);
        else queryParams[key] = [current, value];
      }
      return listAdminCards(queryParams, signal);
    },
  });
  const setsQuery = useQuery({
    queryKey: ['admin', 'sets'],
    queryFn: ({ signal }) => listAdminSets(signal),
  });

  const refresh = () => queryClient.invalidateQueries({ queryKey: ['admin'] });

  const save = useMutation({
    mutationFn: async ({ target, form }: { target: EditorTarget; form: CardForm }) =>
      target.mode === 'create'
        ? createAdminCard({ set_id: form.set_id, card_id: form.card_id, ...cardInput(form) })
        : patchAdminCard(target.card.set_id, target.card.card_id, cardInput(form)),
    onSuccess: (card, { target }) => {
      pushToast({ kind: 'success', message: t('cards.saved') });
      setEditor(null);
      setFieldErrors({});
      setFormError(null);
      void refresh();
      if (target.mode === 'edit') void offerCopies(target.card, card);
    },
    onError: (error: unknown) => {
      if (error instanceof ApiError && error.kind === 'http' && error.status === 400) {
        // every field of the form, the set and number included (CM-j); else the form alert
        const mapped = cardFieldErrors(error.details, i18n, t('cards.number.invalid'));
        setFieldErrors(mapped);
        setFormError(Object.keys(mapped).length === 0 ? translateError(error, i18n) : null);
      } else {
        setFieldErrors({});
        setFormError(translateError(error, i18n));
      }
    },
  });

  /** F13-i G5: a fix of a synced field of a base card is offered to the copies with the old value. */
  const offerCopies = async (before: AdminCard, after: AdminCard) => {
    if (isCopySet(before.set_id)) return;
    const changes = changedFields(before, after);
    if (changes.length === 0) return;
    try {
      const { items } = await listAdminCardCopies(before.set_id, before.card_id);
      const offers = copyOffers(changes, items);
      if (offers.length > 0) setCopies({ base: after, offers });
    } catch (error) {
      pushToast({
        kind: 'error',
        message: t('cards.copies.lookupFailed', {
          name: after.name,
          reason: translateError(error, i18n),
        }),
      });
    }
  };

  const editing = (card: AdminCard) => editor?.mode === 'edit' && editor.card.key === card.key;

  // The question closes either way; the outcome is a toast, never text hidden behind a dialog.
  const remove = useMutation({
    mutationFn: (card: AdminCard) => deleteAdminCard(card.set_id, card.card_id),
    onSuccess: (_data, card) => {
      setDeleting(null);
      if (editing(card)) setEditor(null);
      pushToast({ kind: 'success', message: t('cards.deleted') });
      void refresh();
    },
    onError: (error: unknown, card) => {
      setDeleting(null);
      const reason = translateError(error, i18n);
      if (editing(card)) setFormError(reason);
      pushToast({ kind: 'error', message: t('cards.deleteFailed', { name: card.name, reason }) });
    },
  });

  const setParam = (key: string, value: string | null) =>
    setParams(
      (previous) => {
        const next = new URLSearchParams(previous);
        next.delete('page');
        if (value === null || value === '') next.delete(key);
        else next.set(key, value);
        return next;
      },
      { replace: true },
    );

  if (query.isPending) {
    return (
      <>
        <PageHeader title={t('cards.title')} subtitle={t('cards.subtitle')} />
        <Skeleton label={t('cards.title')} lines={4} />
      </>
    );
  }

  if (query.isError) {
    return (
      <>
        <PageHeader title={t('cards.title')} subtitle={t('cards.subtitle')} />
        <ErrorState message={common('errorState.title')} onRetry={() => void query.refetch()} />
      </>
    );
  }

  const { items, meta } = query.data;
  const sets = sortSetsNewestFirst(setsQuery.data ?? [], (set) => set.release_date);
  const editorKey = editor?.mode === 'edit' ? editor.card.key : 'new';
  const editorTitle = editor?.mode === 'edit' ? editor.card.name : t('cards.new');

  const openEditor = (target: EditorTarget) => {
    setFieldErrors({});
    setFormError(null);
    setEditor(target);
  };

  const editorPane = editor && (
    <CardEditor
      key={editorKey}
      initial={editor.mode === 'edit' ? editor.card : null}
      setIds={sets.map((set) => set.id)}
      fieldErrors={fieldErrors}
      formError={formError}
      pending={save.isPending}
      offline={offline}
      offlineHint={common('offline.editDisabled')}
      onSave={(form) => save.mutate({ target: editor, form })}
      onCancel={() => setEditor(null)}
      onDelete={() => {
        if (editor.mode === 'edit') setDeleting(editor.card);
      }}
    />
  );

  const pagination = (
    <Pagination
      page={meta.page}
      pages={meta.pages}
      onChange={(page) => setParam('page', String(page))}
    />
  );

  return (
    <>
      <PageHeader
        title={t('cards.title')}
        subtitle={t('cards.subtitle')}
        actions={
          <Button
            disabled={offline}
            title={offline ? common('offline.editDisabled') : undefined}
            onClick={() => openEditor({ mode: 'create' })}
          >
            {t('cards.new')}
          </Button>
        }
      />
      <div className={styles.filters}>
        <label className={styles.filterField}>
          {t('cards.filters.allSets')}
          <Select
            aria-label={t('cards.filters.allSets')}
            value={params.get('set') ?? ''}
            disabled={offline}
            onChange={(event) => setParam('set', event.target.value || null)}
          >
            <option value="">{t('cards.filters.allSets')}</option>
            {sets.map((set) => (
              <option key={set.id} value={set.id}>
                {set.id}
              </option>
            ))}
          </Select>
        </label>
        <label className={styles.filterField}>
          {t('cards.filters.allRarities')}
          <Select
            aria-label={t('cards.filters.allRarities')}
            value={params.get('rarity') ?? ''}
            disabled={offline}
            onChange={(event) => setParam('rarity', event.target.value || null)}
          >
            <option value="">{t('cards.filters.allRarities')}</option>
            {RARITIES.map((rarity) => (
              <option key={rarity} value={rarity}>
                {rarity}
              </option>
            ))}
          </Select>
        </label>
        <label className={styles.filterField}>
          {t('cards.filters.type')}
          <Input
            aria-label={t('cards.filters.type')}
            value={params.get('type') ?? ''}
            disabled={offline}
            onChange={(event) => setParam('type', event.target.value || null)}
          />
        </label>
        <label className={styles.filterField}>
          {t('cards.filters.search')}
          <Input
            aria-label={t('cards.filters.search')}
            value={search}
            disabled={offline}
            onChange={(event) => setSearch(event.target.value)}
          />
        </label>
        <Switch
          label={t('cards.filters.missingImage')}
          checked={params.get('missing_image') === 'true'}
          disabled={offline}
          onCheckedChange={(checked) => setParam('missing_image', checked ? 'true' : null)}
        />
        {desktop && (
          <label className={styles.filterField}>
            {t('cards.filters.pageSize')}
            <Select
              aria-label={t('cards.filters.pageSize')}
              value={params.get('per_page') ?? '50'}
              disabled={offline}
              onChange={(event) => setParam('per_page', event.target.value)}
            >
              {['50', '100', '200'].map((size) => (
                <option key={size} value={size}>
                  {size}
                </option>
              ))}
            </Select>
          </label>
        )}
      </div>
      {items.length === 0 ? (
        <EmptyState title={t('cards.title')} body={t('cards.empty')} />
      ) : desktop ? (
        <div className={wide ? styles.layout : undefined}>
          <div className={styles.main}>
            <TableScroll>
              <table className={styles.table}>
                <caption className="sr-only">{t('cards.caption')}</caption>
                <thead>
                  <tr>
                    <th scope="col">{t('cards.columns.image')}</th>
                    <th scope="col">{t('cards.columns.set')}</th>
                    <th scope="col">{t('cards.columns.number')}</th>
                    <th scope="col">{t('cards.columns.name')}</th>
                    <th scope="col">{t('cards.columns.type')}</th>
                    <th scope="col">{t('cards.columns.rarity')}</th>
                    <th scope="col">{t('sets.columns.actions')}</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((item) => (
                    <tr key={item.key}>
                      <td>
                        {item.image ? (
                          <img src={item.image_src ?? ''} alt="" className={styles.thumb} />
                        ) : (
                          <Badge>{t('cards.noImage')}</Badge>
                        )}
                      </td>
                      <td>{item.set_id}</td>
                      <td>{item.card_id}</td>
                      <td>{item.name}</td>
                      <td>{item.type}</td>
                      <td>{item.rarity}</td>
                      <td>
                        <span className={styles.rowActions}>
                          <Button
                            variant="ghost"
                            size="sm"
                            aria-label={t('cards.edit', { name: item.name })}
                            title={
                              offline
                                ? common('offline.editDisabled')
                                : t('cards.edit', { name: item.name })
                            }
                            disabled={offline}
                            onClick={() => openEditor({ mode: 'edit', card: item })}
                          >
                            <Icon name="edit" size={16} />
                          </Button>
                          <Button
                            variant="danger"
                            size="sm"
                            aria-label={t('cards.delete', { name: item.name })}
                            title={
                              offline
                                ? common('offline.editDisabled')
                                : t('cards.delete', { name: item.name })
                            }
                            disabled={offline}
                            onClick={() => setDeleting(item)}
                          >
                            <Icon name="trash" size={16} />
                          </Button>
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </TableScroll>
            {pagination}
          </div>
          {wide && (
            <aside
              className={styles.editorPanel}
              aria-label={editor ? editorTitle : t('cards.pickOne')}
            >
              {editor ? (
                <>
                  <h2 className={styles.editorTitle}>{editorTitle}</h2>
                  {editorPane}
                </>
              ) : (
                <p>{t('cards.pickOne')}</p>
              )}
            </aside>
          )}
        </div>
      ) : (
        <div className={styles.rows}>
          {items.map((item) => (
            <button
              key={item.key}
              type="button"
              className={styles.row}
              onClick={() => openEditor({ mode: 'edit', card: item })}
            >
              {item.image ? (
                <img src={item.image_src ?? ''} alt="" className={styles.thumb} />
              ) : null}
              <span>
                <span className={styles.rowTitle}>{item.name}</span>
                <span className={styles.rowMeta}>
                  {item.set_id} · #{item.card_id} · {item.type}
                </span>
              </span>
            </button>
          ))}
          {pagination}
        </div>
      )}
      {!wide && editor && (
        <EditorDialog phone={!desktop} title={editorTitle} onClose={() => setEditor(null)}>
          {editorPane}
        </EditorDialog>
      )}
      {copies && (
        <CopiesDialog
          base={copies.base}
          offers={copies.offers}
          onDone={(result) => {
            if (result) {
              const { updated, skipped } = copiesOutcome(copies.offers, result);
              const message = [t('cards.copies.updated', { count: updated })];
              if (skipped > 0) message.push(t('cards.copies.skipped', { count: skipped }));
              pushToast({ kind: 'success', message: message.join(' ') });
              void refresh();
            }
            setCopies(null);
          }}
        />
      )}
      <ConfirmDialog
        open={deleting !== null}
        title={deleting ? t('cards.confirmDelete.title', { name: deleting.name }) : ''}
        message={deleting ? t('cards.confirmDelete.body') : ''}
        confirmLabel={common('actions.delete')}
        cancelLabel={common('actions.cancel')}
        danger
        onConfirm={() => {
          if (deleting) remove.mutate(deleting);
        }}
        onCancel={() => setDeleting(null)}
      />
    </>
  );
}

function EditorDialog({
  phone,
  title,
  onClose,
  children,
}: {
  phone: boolean;
  title: string;
  onClose: () => void;
  children: React.ReactNode;
}) {
  return phone ? (
    <Sheet open title={title} onClose={onClose}>
      {children}
    </Sheet>
  ) : (
    <Modal open title={title} onClose={onClose} variant="side">
      {children}
    </Modal>
  );
}
