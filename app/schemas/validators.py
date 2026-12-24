"""
Pydantic schemas for request validation.
"""
import re
import unicodedata
from datetime import datetime, timezone
from typing import Annotated, Literal, Optional, List

from pydantic import (BaseModel, Field, StrictBool, StrictInt, field_validator,
                      model_validator)
from pydantic_core import PydanticCustomError

from app.schemas.deck_content import VISIBILITIES, DeckContentV2
from app.schemas.game_domain import CONDITIONS, GAME_MODES
from app.schemas.profile_domain import BIO_MAX, CITY_MAX, COUNTRY_SET, DISPLAY_NAME_MAX
from app.schemas.prefs_domain import (ACCENTS, BG_INTENSITY_MAX, BG_INTENSITY_MIN,
                                      PLAYSET_SIZE_MAX, PLAYSET_SIZE_MIN,
                                      COLLECTION_VIEWS, DENSITIES)

# One rule for every way of choosing a password: profile update, CLI, registration.
PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 128


# ============== Ban Schemas ==============

class BanListQuery(BaseModel, extra='ignore'):
    """GET /bans query parameters (F2-c S1)."""
    mode: Optional[Literal['1v1', '2v2']] = None

    @field_validator('mode', mode='before')
    @classmethod
    def _mode_literal(cls, v):
        if v is None or v == '':
            return None
        if v not in ('1v1', '2v2'):
            raise PydanticCustomError('literal_error', 'mode must be 1v1 or 2v2')
        return v

    status: Literal['all', 'active', 'upcoming'] = 'all'

    @field_validator('status', mode='before')
    @classmethod
    def _status_literal(cls, v):
        """`all` (default), `active` (in effect today, UTC) or `upcoming` (bans effective date)."""
        if v is None or v == '':
            return 'all'
        if v not in ('all', 'active', 'upcoming'):
            raise PydanticCustomError('literal_error', 'status must be active, upcoming or all')
        return v


# ============== Card List Query ==============

ShortStr = Annotated[str, Field(max_length=50)]


class CardListQuery(BaseModel, extra='ignore'):
    """GET /cards query parameters (F2-c S2)."""
    q: Optional[str] = Field(None, max_length=100)
    text: Optional[str] = Field(None, max_length=100)
    set: List[ShortStr] = Field(default_factory=list)
    domain: List[ShortStr] = Field(default_factory=list)
    type: List[ShortStr] = Field(default_factory=list)
    supertype: List[ShortStr] = Field(default_factory=list)
    exclude_supertype: List[ShortStr] = Field(default_factory=list)
    rarity: List[ShortStr] = Field(default_factory=list)
    tag: List[ShortStr] = Field(default_factory=list)
    domain_match: Literal['any', 'all', 'subset'] = 'any'
    energy_min: Optional[int] = Field(None, ge=0, le=99)
    energy_max: Optional[int] = Field(None, ge=0, le=99)
    power_min: Optional[int] = Field(None, ge=0, le=99)
    power_max: Optional[int] = Field(None, ge=0, le=99)
    might_min: Optional[int] = Field(None, ge=0, le=99)
    might_max: Optional[int] = Field(None, ge=0, le=99)
    price_min: Optional[float] = Field(None, ge=0, le=100000)
    price_max: Optional[float] = Field(None, ge=0, le=100000)
    owned: Literal['any', 'owned', 'missing'] = 'any'
    banned_in: Optional[Literal['1v1', '2v2', 'any']] = None
    base_only: bool = False
    sort: Literal['number', 'name', 'price', 'trend_7d', 'trend_30d',
                  'rarity', 'energy', 'power', 'might'] = 'number'
    dir: Literal['asc', 'desc'] = 'asc'
    page: int = Field(default=1, ge=1, le=10000)
    per_page: int = Field(default=50, ge=1, le=200)

    @field_validator('set', 'domain', 'type', 'supertype', 'exclude_supertype',
                     'rarity', 'tag', mode='after')
    @classmethod
    def _limit_repeated(cls, v):
        if len(v) > 50:
            raise PydanticCustomError(
                'too_long', 'at most 50 values', {'max_length': 50})
        return v


class ProductListQuery(BaseModel, extra='ignore'):
    """GET /products query parameters (F14-b S3)."""
    q: Optional[str] = Field(None, max_length=100)
    kind: List[ShortStr] = Field(default_factory=list)
    set: List[ShortStr] = Field(default_factory=list)
    owned: Literal['any', 'owned', 'missing'] = 'any'
    listed: Literal['true', 'any'] = 'true'
    sort: Literal['name', 'price', 'change_7d', 'change_30d'] = 'name'
    dir: Literal['asc', 'desc'] = 'asc'
    page: int = Field(default=1, ge=1, le=10000)
    per_page: int = Field(default=48, ge=24, le=96)

    @field_validator('kind', 'set', mode='after')
    @classmethod
    def _limit_repeated(cls, v):
        if len(v) > 50:
            raise PydanticCustomError(
                'too_long', 'at most 50 values', {'max_length': 50})
        return v


class CollectionListQuery(BaseModel, extra='ignore'):
    """GET /collection query parameters (F3-b S1)."""
    q: Optional[str] = Field(None, max_length=100)
    set: List[ShortStr] = Field(default_factory=list)
    domain: List[ShortStr] = Field(default_factory=list)
    type: List[ShortStr] = Field(default_factory=list)
    rarity: List[ShortStr] = Field(default_factory=list)
    condition: List[ShortStr] = Field(default_factory=list)
    language: List[ShortStr] = Field(default_factory=list)
    location: List[ShortStr] = Field(default_factory=list)   # location codes (F16-b)
    foil: Literal['any', 'foil', 'nonfoil'] = 'any'
    selling: Literal['any', 'yes', 'no'] = 'any'
    has_purchase: Literal['any', 'yes', 'no'] = 'any'
    sort: Literal['number', 'name', 'price', 'qty', 'value', 'pl', 'trend_7d', 'updated',
                  'rarity'] = 'number'
    dir: Literal['asc', 'desc'] = 'asc'
    page: int = Field(default=1, ge=1, le=10000)
    per_page: int = Field(default=50, ge=25, le=200)

    @field_validator('set', 'domain', 'type', 'rarity', 'condition', 'language', 'location',
                     mode='after')
    @classmethod
    def _limit_repeated(cls, v):
        if len(v) > 50:
            raise PydanticCustomError(
                'too_long', 'at most 50 values', {'max_length': 50})
        return v


class CollectionExportQuery(CollectionListQuery):
    """GET /collection/export query: every list filter plus the format (F3-d S1). The sort and
    page parameters of the list are accepted and ignored."""
    format: Literal['rbapp', 'cardmarket'] = 'rbapp'
    only_selling: bool = False


class ImportPreviewBody(BaseModel, extra='ignore'):
    """POST /collection/import/preview body (F3-e S2). The size and row limits are checked by
    the service so they can report `out_of_range`."""
    text: str
    format: Literal['auto', 'rbapp'] = 'auto'


class ImportCommitBody(BaseModel, extra='ignore'):
    """POST /collection/import/commit body (F3-e S5)."""
    preview_id: str = Field(..., min_length=1, max_length=64)
    mode: Literal['add', 'replace']


# ============== Collection write API (F3-c) ==============

_Money = Annotated[float, Field(ge=0, le=999999.99)]
_Condition = Optional[Literal[CONDITIONS]]
_Qty = Annotated[StrictInt, Field(ge=1, le=9999)]


def _language(value):
    """1-40 characters or None; an empty text is no language."""
    if value is None:
        return None
    value = value.strip()
    return value or None


class CollectionLineCreate(BaseModel, extra='ignore'):
    """POST /collection body (F3-c S2). Extra keys are ignored, so the line returned by a
    DELETE can be posted back as it is (undo)."""
    set_id: str = Field(..., min_length=1, max_length=50)
    card_id: str = Field(..., min_length=1, max_length=50)
    foil: StrictBool = False
    qty: _Qty
    condition: _Condition = None
    language: Optional[str] = Field(None, max_length=40)
    purchase_price: Optional[_Money] = None
    selling: StrictBool = False
    sell_qty: Optional[Annotated[StrictInt, Field(ge=0, le=9999)]] = None
    sell_price: Optional[_Money] = None

    _language = field_validator('language')(lambda cls, v: _language(v))


def _parse_stamp(value):
    """ISO date-time (naive or with `Z`/offset) to a naive UTC datetime."""
    if value is None:
        return None
    try:
        moment = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        raise PydanticCustomError('invalid_format', 'must be an ISO date-time') from None
    if moment.tzinfo is not None:
        moment = moment.astimezone(timezone.utc).replace(tzinfo=None)
    return moment


class CollectionLinePatch(BaseModel, extra='ignore'):
    """PATCH /collection/<id> body (F3-c S3): only the keys that were sent change."""
    qty: Optional[_Qty] = None
    condition: _Condition = None
    language: Optional[str] = Field(None, max_length=40)
    purchase_price: Optional[_Money] = None
    selling: Optional[StrictBool] = None
    sell_qty: Optional[Annotated[StrictInt, Field(ge=0, le=9999)]] = None
    sell_price: Optional[_Money] = None
    if_updated_at: Optional[str] = None

    _language = field_validator('language')(lambda cls, v: _language(v))

    @model_validator(mode='after')
    def _no_null_qty_or_selling(self):
        for name in ('qty', 'selling'):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise PydanticCustomError('missing', f'{name} cannot be null')
        return self

    @field_validator('if_updated_at', mode='after')
    @classmethod
    def _stamp(cls, v):
        _parse_stamp(v)
        return v

    @property
    def updated_stamp(self):
        return _parse_stamp(self.if_updated_at)


class CollectionSplit(BaseModel, extra='ignore'):
    """POST /collection/<id>/split body (F3-c S5)."""
    qty: _Qty
    condition: _Condition = None
    language: Optional[str] = Field(None, max_length=40)
    purchase_price: Optional[_Money] = None
    selling: Optional[StrictBool] = None
    sell_price: Optional[_Money] = None

    _language = field_validator('language')(lambda cls, v: _language(v))


class CollectionBulkSet(BaseModel, extra='ignore'):
    """The `set` part of POST /collection/bulk (F3-c S6)."""
    condition: _Condition = None
    language: Optional[str] = Field(None, max_length=40)
    selling: Optional[StrictBool] = None
    sell_qty_rule: Optional[Literal['all', 'none', 'keep_n']] = None
    keep: Optional[Annotated[StrictInt, Field(ge=1, le=9)]] = None
    sell_price: Optional[_Money] = None
    purchase_price: Optional[_Money] = None
    # F16-x: absent = every line keeps its locations; an id = all the copies of each line go
    # there; null = all of them become unassigned (sent null is a value: model_fields_set)
    location_id: Optional[Annotated[StrictInt, Field(ge=1)]] = None

    _language = field_validator('language')(lambda cls, v: _language(v))

    @model_validator(mode='after')
    def _keep_goes_with_keep_n(self):
        if self.sell_qty_rule == 'keep_n' and self.keep is None:
            raise PydanticCustomError('missing', 'keep is required with sell_qty_rule keep_n')
        return self


class CollectionBulk(BaseModel, extra='ignore'):
    """POST /collection/bulk body: `{ids, set: {...}}` or `{ids, delete: true}` (F3-c S6)."""
    ids: List[Annotated[StrictInt, Field(ge=1)]] = Field(..., min_length=1, max_length=1000)
    set: Optional[CollectionBulkSet] = None
    delete: Optional[StrictBool] = None

    @model_validator(mode='after')
    def _one_action(self):
        has_set = self.set is not None and bool(self.set.model_fields_set)
        if has_set == bool(self.delete):
            raise PydanticCustomError(
                'invalid_value', 'send exactly one of a non-empty "set" or "delete": true')
        return self


class KeepPlaysetBody(BaseModel, extra='ignore'):
    """POST /collection/keep-playset body (F3-c S7)."""
    set_id: str = Field(..., min_length=1, max_length=50)
    card_id: str = Field(..., min_length=1, max_length=50)
    keep: StrictBool


# ============== Owned products (F14-c) ==============

def _note(value):
    """Up to 200 characters or None; an empty text is no note."""
    if value is None:
        return None
    value = value.strip()
    return value or None


class UserProductCreate(BaseModel, extra='ignore'):
    """POST /me/products body (F14-c S4). Extra keys are ignored, so the line returned by a
    DELETE can be posted back with its `product_id` (undo)."""
    product_id: Annotated[StrictInt, Field(ge=1)]
    quantity: _Qty
    purchase_price: Optional[_Money] = None
    note: Optional[str] = Field(None, max_length=200)

    _note = field_validator('note')(lambda cls, v: _note(v))


class UserProductPatch(BaseModel, extra='ignore'):
    """PATCH /me/products/<id> body (F14-c S4): only the keys that were sent change; `null`
    clears the purchase price or the note."""
    quantity: Optional[_Qty] = None
    purchase_price: Optional[_Money] = None
    note: Optional[str] = Field(None, max_length=200)

    _note = field_validator('note')(lambda cls, v: _note(v))

    @model_validator(mode='after')
    def _no_null_quantity(self):
        if 'quantity' in self.model_fields_set and self.quantity is None:
            raise PydanticCustomError('missing', 'quantity cannot be null')
        return self


# ============== Storage locations (F16-b) ==============

_LOCATION_CODE_RE = re.compile(r'[A-Za-z0-9-]+')
_LocationId = Annotated[StrictInt, Field(ge=1)]


def _location_code(value):
    """1-32 letters, digits or `-` (the length is checked by the field)."""
    if value is not None and not _LOCATION_CODE_RE.fullmatch(value):
        raise PydanticCustomError('invalid_format', 'use letters, digits and -')
    return value


_LocationCode = Annotated[str, Field(min_length=1, max_length=32)]


class LocationCreate(BaseModel, extra='ignore'):
    """POST /locations body (F16-b S2)."""
    code: _LocationCode
    description: Optional[str] = Field(None, max_length=200)

    _code = field_validator('code')(lambda cls, v: _location_code(v))
    _description = field_validator('description')(lambda cls, v: _note(v))


class LocationPatch(BaseModel, extra='ignore'):
    """PATCH /locations/<id> body (F16-b S4): only the keys that were sent change; `null`
    clears the description."""
    code: Optional[_LocationCode] = None
    description: Optional[str] = Field(None, max_length=200)
    locked: Optional[StrictBool] = None

    _code = field_validator('code')(lambda cls, v: _location_code(v))
    _description = field_validator('description')(lambda cls, v: _note(v))

    @model_validator(mode='after')
    def _no_null_code_or_locked(self):
        for name in ('code', 'locked'):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise PydanticCustomError('missing', f'{name} cannot be null')
        return self


class LocationOrder(BaseModel, extra='ignore'):
    """PUT /locations/order body (F16-b S6): every location id of the user, once."""
    ids: List[_LocationId] = Field(..., max_length=1000)


class LocationCodeQuery(BaseModel, extra='ignore'):
    """GET /locations/next-code query (F16-b S3)."""
    bump: Literal['block', 'row', 'pack']
    after: Optional[str] = Field(None, max_length=32)


class LineLocationAssignment(BaseModel, extra='ignore'):
    location_id: _LocationId
    qty: _Qty


class LineLocationsPut(BaseModel, extra='ignore'):
    """PUT /collection/<id>/locations body (F16-b S8): the whole new assignment."""
    assignments: List[LineLocationAssignment] = Field(..., max_length=1000)

    @model_validator(mode='after')
    def _each_location_once(self):
        ids = [row.location_id for row in self.assignments]
        if len(ids) != len(set(ids)):
            raise PydanticCustomError('invalid_value', 'each location at most once')
        return self


class LineLocationsMove(BaseModel, extra='ignore'):
    """POST /collection/<id>/locations/move body (F16-b S9); `null` is unassigned."""
    from_location_id: Optional[_LocationId] = None
    to_location_id: Optional[_LocationId] = None
    qty: _Qty

    @model_validator(mode='after')
    def _two_different_sides(self):
        if self.from_location_id == self.to_location_id:
            raise PydanticCustomError('invalid_value',
                                      'from_location_id and to_location_id must differ')
        return self


# ============== Decks v2 (F5-d) ==============


def _deck_name(value):
    return value.strip() if isinstance(value, str) else value


def _not_null(value, info):
    if value is None:
        raise PydanticCustomError('invalid_value', '{field} cannot be null',
                                  {'field': info.field_name})
    return value


_DeckName = Annotated[str, Field(min_length=1, max_length=80)]
_DeckMode = Literal[GAME_MODES]                 # a tuple subscript means Literal['1v1', '2v2']
_Visibility = Literal[VISIBILITIES]


class DeckCreate(BaseModel, extra='ignore'):
    """POST /decks body (F5-d S1): the name is trimmed."""
    name: _DeckName
    mode: _DeckMode

    _name = field_validator('name', mode='before')(lambda cls, v: _deck_name(v))


class DeckPatch(BaseModel, extra='ignore'):
    """PATCH /decks/<id> body (F5-d S4): only the keys that were sent change; none is nullable."""
    name: Optional[_DeckName] = None
    mode: Optional[_DeckMode] = None
    visibility: Optional[_Visibility] = None

    _name = field_validator('name', mode='before')(lambda cls, v: _deck_name(v))
    _nulls = field_validator('name', 'mode', 'visibility')(
        lambda cls, v, info: _not_null(v, info))


class DeckDuplicate(BaseModel, extra='ignore'):
    """POST /decks/<id>/duplicate body: an optional name (trimmed; blank or null = the
    default `<name> (copy)`)."""
    name: Optional[_DeckName] = None

    _name = field_validator('name', mode='before')(lambda cls, v: _deck_name(v) or None)


class DeckContentPut(BaseModel, extra='ignore'):
    """PUT /decks/<id>/content body (F5-d S7): the whole content v2 of the current version."""
    content: DeckContentV2


class DeckVersionCreate(BaseModel, extra='ignore'):
    """POST /decks/<id>/versions body (F5-d S10): an optional note (empty = none)."""
    note: Optional[str] = Field(None, max_length=200)

    _note = field_validator('note')(lambda cls, v: _note(v))


class DeckDiffQuery(BaseModel, extra='ignore'):
    """GET /decks/<id>/diff query (F5-d S13): two version numbers of the deck."""
    a: int = Field(..., ge=1)
    b: int = Field(..., ge=1)


# Deck text import limits (F5-e S5): UTF-8 bytes and lines (a final newline ends a line).
DECK_TEXT_MAX_BYTES = 64 * 1024
DECK_TEXT_MAX_LINES = 2000


def _deck_text(value):
    if len(value.encode('utf-8')) > DECK_TEXT_MAX_BYTES:
        raise PydanticCustomError('too_long', 'text is longer than {max_length} bytes',
                                  {'max_length': DECK_TEXT_MAX_BYTES})
    lines = re.split(r'\r\n|\r|\n', value)
    if len(lines) - (lines[-1] == '') > DECK_TEXT_MAX_LINES:
        raise PydanticCustomError('too_long', 'text has more than {max_length} lines',
                                  {'max_length': DECK_TEXT_MAX_LINES})
    return value


class DeckImportPreview(BaseModel, extra='ignore'):
    """POST /decks/import/preview body (F5-e S5). `format` is checked by the service so an
    unknown one is `import_format_unknown`, not a validation error."""
    text: str
    format: str = 'auto'

    _text = field_validator('text')(lambda cls, v: _deck_text(v))


class DeckImport(DeckImportPreview):
    """POST /decks/import body (F5-e S6): a blank name means "from the legend"."""
    name: Optional[_DeckName] = None
    mode: _DeckMode = GAME_MODES[0]

    _name = field_validator('name', mode='before')(lambda cls, v: _deck_name(v) or None)


class DeckExportQuery(BaseModel, extra='ignore'):
    """GET /decks/<id>/export query (F5-e S8)."""
    format: str = 'text'


# ============== Wishlists (F3-f-2) ==============

_WishlistName = Annotated[str, Field(min_length=1, max_length=80)]
_WishlistId = Annotated[StrictInt, Field(ge=1)]
_WishQty = Annotated[StrictInt, Field(ge=1, le=99)]
_WishFoil = Literal['any', 'N', 'S']
_CardKey = Annotated[str, Field(min_length=1, max_length=50)]


class DeckMissingToWishlist(BaseModel, extra='ignore'):
    """POST /decks/<id>/missing-to-wishlist body (F5-f): the target list; absent or null = the
    default list."""
    wishlist_id: Optional[_WishlistId] = None


class DeckToCollectionCopy(BaseModel, extra='ignore'):
    """One choice of POST /decks/<id>/to-collection: `qty` copies of a printing, foil or not."""
    set: _CardKey
    id: _CardKey
    foil: StrictBool = False
    qty: Annotated[StrictInt, Field(ge=1, le=99)]


class DeckToCollection(BaseModel, extra='ignore'):
    """POST /decks/<id>/to-collection body (deck to collection, 2026-12-24): the chosen copies
    (1-200 choices), condition and language (absent or null = NM / English, applied by the
    service) and the location the copies go to (required)."""
    copies: List[DeckToCollectionCopy] = Field(..., min_length=1, max_length=200)
    condition: _Condition = None
    language: Optional[str] = Field(None, max_length=40)
    location_id: Annotated[StrictInt, Field(ge=1)]

    _language = field_validator('language')(lambda cls, v: _language(v))


class WishlistCreate(BaseModel, extra='ignore'):
    """POST /wishlists body: the name is trimmed (1-80 characters)."""
    name: _WishlistName

    _name = field_validator('name', mode='before')(lambda cls, v: _deck_name(v))


class WishlistUpdate(BaseModel, extra='ignore'):
    """PATCH /wishlists/<id> body: only the keys that were sent change; none is nullable."""
    name: Optional[_WishlistName] = None
    is_default: Optional[StrictBool] = None

    _name = field_validator('name', mode='before')(lambda cls, v: _deck_name(v))
    _nulls = field_validator('name', 'is_default')(lambda cls, v, info: _not_null(v, info))


class WishlistOrder(BaseModel, extra='ignore'):
    """PUT /wishlists/order body: every list id of the user, once."""
    ids: List[_WishlistId] = Field(..., max_length=1000)


class WishlistLinesQuery(BaseModel, extra='ignore'):
    """GET /wishlists/<id>/lines query: `q` keeps the lines whose name contains it."""
    q: Optional[str] = Field(None, max_length=200)


class WishlistLineCreate(BaseModel, extra='ignore'):
    """POST /wishlists/<id>/lines body. The target is a printing (`set_id` + `card_id`) or,
    when both are null, a card `name` (any printing). Extra keys are ignored, so the line
    returned by a DELETE can be posted back as it is (undo)."""
    set_id: Optional[_CardKey] = None
    card_id: Optional[_CardKey] = None
    name: Optional[str] = Field(None, max_length=200)
    foil: _WishFoil = 'any'
    qty: _WishQty = 1
    max_price: Optional[_Money] = None
    note: Optional[str] = Field(None, max_length=200)

    _note = field_validator('note')(lambda cls, v: _note(v))
    _name = field_validator('name')(lambda cls, v: _note(v))

    @model_validator(mode='after')
    def _one_target(self):
        if (self.set_id is None) != (self.card_id is None):
            raise PydanticCustomError('invalid_value', 'set_id and card_id go together')
        if self.set_id is None and self.name is None:
            raise PydanticCustomError('missing', 'send set_id and card_id, or name')
        return self


class WishlistLineUpdate(BaseModel, extra='ignore'):
    """PATCH /wishlists/<id>/lines/<line_id> body: only the keys that were sent change;
    `null` clears the max price or the note."""
    qty: Optional[_WishQty] = None
    foil: Optional[_WishFoil] = None
    max_price: Optional[_Money] = None
    note: Optional[str] = Field(None, max_length=200)

    _note = field_validator('note')(lambda cls, v: _note(v))
    _nulls = field_validator('qty', 'foil')(lambda cls, v, info: _not_null(v, info))


class WishlistLinesMove(BaseModel, extra='ignore'):
    """POST /wishlists/<id>/lines/move body: lines of the list to another list of the user."""
    line_ids: List[_WishlistId] = Field(..., min_length=1, max_length=100)
    to_list_id: _WishlistId
    mode: Literal['move', 'copy']


def _query_int(value):
    """A digit string of a query to an int; anything else is left to Pydantic."""
    if isinstance(value, str) and value.lstrip('-').isdigit():
        return int(value)
    return value


def _query_flag(value):
    """`true` / `false` (any case) of a query string; anything else is left to Pydantic."""
    if isinstance(value, str) and value.lower() in ('true', 'false'):
        return value.lower() == 'true'
    return value


class WishlistAlertsQuery(BaseModel, extra='ignore'):
    """GET /wishlist-alerts query (F4-g-2): `unread=true` keeps the unread alerts."""
    unread: StrictBool = False
    page: int = Field(default=1, ge=1, le=10000)
    per_page: Literal[25, 50, 100] = 25

    _ints = field_validator('page', 'per_page', mode='before')(
        lambda cls, v: _query_int(v))
    _flag = field_validator('unread', mode='before')(lambda cls, v: _query_flag(v))


class WishlistAlertsRead(BaseModel, extra='ignore'):
    """POST /wishlist-alerts/read body (F4-g-2): `ids` absent, null or empty = every unread
    alert of the caller."""
    ids: Optional[List[_WishlistId]] = Field(None, max_length=500)


# ============== Card Prices Query ==============


class CardPricesQuery(BaseModel, extra='ignore'):
    """GET /cards/<set>/<id>/prices query parameters (F2-d S8)."""
    range: Literal['30d', '90d', '1y', 'all'] = '90d'


class ProductPricesQuery(BaseModel, extra='ignore'):
    """GET /products/<id>/prices query parameters (F14-b S5)."""
    range: Literal['30d', '90d', '1y', 'all'] = '90d'


# ============== Auth Schemas ==============

USERNAME_PATTERN = re.compile(r'[A-Za-z0-9_.-]{3,32}')
EMAIL_MAX_LENGTH = 120
_EMAIL_PATTERN = re.compile(r'[^@\s]+@[^@\s]+\.[^@\s]+')


class LoginRequest(BaseModel):
    """Login input (LOGIN-9): only non-empty. No username pattern, so legacy names such as
    'Old User (1)' keep working; the upper bounds only stop absurd inputs."""
    username: str = Field(..., min_length=1, max_length=255)
    password: str = Field(..., min_length=1, max_length=1024)
    # API-5: the SPA sends true by default. StrictBool refuses "yes" and 1.
    remember: StrictBool = False


class RegisterRequest(BaseModel):
    """Register input (LOGIN-9) of POST /auth/register. Extra fields (for
    example `is_admin`) are ignored by Pydantic and never reach the model."""
    username: str = Field(...)
    # Optional (F9-b S4, D-F9-1): absent, null or blank after trim = no e-mail.
    email: Optional[str] = None
    password: str = Field(..., min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)

    @field_validator('username')
    @classmethod
    def validate_username(cls, v: str) -> str:
        if not USERNAME_PATTERN.fullmatch(v):
            raise PydanticCustomError(
                'invalid_format', 'Username must be 3-32 characters: letters, digits, ".", "_" or "-"')
        return v

    @field_validator('email')
    @classmethod
    def validate_email(cls, v: Optional[str]) -> Optional[str]:
        if v is None or not v.strip():
            return None
        v = v.strip()
        if len(v) > EMAIL_MAX_LENGTH:
            raise PydanticCustomError(
                'string_too_long', 'Email must have at most {max_length} characters',
                {'max_length': EMAIL_MAX_LENGTH})
        if not _EMAIL_PATTERN.fullmatch(v):
            raise PydanticCustomError('invalid_format', 'Invalid email format')
        return v


# ============== Preferences Schemas ==============

def _one_of(values: tuple[str, ...]):
    """`Literal[...]` over a domain tuple (PREF-2)."""
    return Literal[values]          # a tuple subscript means Literal['a', 'b']


class PrefsUpdate(BaseModel):
    """PATCH /me/prefs body (PREF-4, D7, R12).

    Every field is optional and `None` means Auto. The caller applies only
    `model_fields_set`: absent = unchanged, `null` = reset. Unknown fields are
    ignored (never stored), so an older server tolerates a newer client and an
    old client's `lang` (dropped in F11-f) is ignored, not refused.
    `bg_intensity` is a strict integer: `true`, `50.0` and `"50"` are refused.
    """
    density: Optional[_one_of(DENSITIES)] = None
    accent: Optional[_one_of(ACCENTS)] = None
    bg_intensity: Optional[Annotated[StrictInt, Field(ge=BG_INTENSITY_MIN,
                                                      le=BG_INTENSITY_MAX)]] = None
    collection_view: Optional[_one_of(COLLECTION_VIEWS)] = None
    playset_size: Optional[Annotated[StrictInt, Field(ge=PLAYSET_SIZE_MIN,
                                                      le=PLAYSET_SIZE_MAX)]] = None


# ============== Profile Schemas ==============

CURRENT_PASSWORD_REQUIRED = 'current_password is required to change the password'


class ProfileUpdate(BaseModel):
    """E-mail and password fields of PATCH /me/account.

    F9-b S5: a `null` or blank e-mail (after trim) means "remove it" (the route tells an absent
    key from a `null` one through `model_fields_set`). Whether a new password needs the
    current one depends on the account (an account without a password needs a recent
    re-authentication instead), so that check lives in `app.services.account`, with the same
    400 body as before (`CURRENT_PASSWORD_REQUIRED`).
    """
    email: Optional[str] = Field(None, max_length=120)
    password: Optional[str] = Field(None, min_length=PASSWORD_MIN_LENGTH,
                                    max_length=PASSWORD_MAX_LENGTH)
    # Generous bound: it only has to fit whatever password the account already has.
    current_password: Optional[str] = Field(None, max_length=1024)

    @field_validator('email')
    @classmethod
    def validate_email(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            v = v.strip()
            if not v:
                return None
            if '@' not in v:
                raise ValueError('Invalid email format')
        return v


class AccountUpdate(ProfileUpdate):
    """PATCH /me/account: a ProfileUpdate that must change something: the `email` key sent
    (a value, or `null` / blank to remove it) or a new password."""

    @model_validator(mode='after')
    def something_to_change(self):
        if 'email' not in self.model_fields_set and self.password is None:
            raise ValueError('Send an email or a new password')
        return self


# ============== Profile and re-authentication (F9-b) ==============

def _has_control(value: str, allowed: str = '') -> bool:
    """True when `value` holds a control character (Unicode Cc) other than `allowed`."""
    return any(unicodedata.category(ch) == 'Cc' and ch not in allowed for ch in value)


def _profile_text(value: Optional[str], *, label: str, max_length: int,
                  line_breaks: bool = False) -> Optional[str]:
    """Trim; blank = None (cleared); then the length and control-character rules (S8)."""
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    if _has_control(value, '\n\r' if line_breaks else ''):
        raise PydanticCustomError('invalid_format',
                                  f'{label} must not contain control characters')
    if len(value) > max_length:
        raise PydanticCustomError('string_too_long',
                                  f'{label} must have at most {{max_length}} characters',
                                  {'max_length': max_length})
    return value


class ProfilePatch(BaseModel):
    """PATCH /me body (F9-b S8). Absent = unchanged (the route applies `model_fields_set`
    only); `null` or blank = cleared. Unknown keys (`username`, `email`, ...) are ignored."""
    display_name: Optional[str] = None
    bio: Optional[str] = None
    country: Optional[str] = None
    city: Optional[str] = None

    @field_validator('display_name')
    @classmethod
    def _display_name(cls, v: Optional[str]) -> Optional[str]:
        return _profile_text(v, label='Display name', max_length=DISPLAY_NAME_MAX)

    @field_validator('bio')
    @classmethod
    def _bio(cls, v: Optional[str]) -> Optional[str]:
        return _profile_text(v, label='Bio', max_length=BIO_MAX, line_breaks=True)

    @field_validator('city')
    @classmethod
    def _city(cls, v: Optional[str]) -> Optional[str]:
        return _profile_text(v, label='City', max_length=CITY_MAX)

    @field_validator('country')
    @classmethod
    def _country(cls, v: Optional[str]) -> Optional[str]:
        if v is None or not v.strip():
            return None
        code = v.strip().upper()
        if code not in COUNTRY_SET:
            raise PydanticCustomError('invalid_value',
                                      'Country must be an ISO 3166-1 alpha-2 code')
        return code


class ReauthRequest(BaseModel):
    """POST /me/reauth body (F9-b S11): exactly one of `password` or `code` (TOTP, F9-d)."""
    password: Optional[str] = Field(None, min_length=1, max_length=1024)
    code: Optional[str] = Field(None, max_length=64)

    @model_validator(mode='after')
    def exactly_one(self):
        if (self.password is None) == (self.code is None):
            raise ValueError('Send either a password or a code')
        return self


class MfaSignIn(BaseModel):
    """POST /auth/mfa body (F9-e S4): exactly one of `code` (TOTP) or `recovery_code`. Their
    shape is checked by `app.services.mfa` (a malformed code is a wrong code)."""
    code: Optional[str] = Field(None, min_length=1, max_length=64)
    recovery_code: Optional[str] = Field(None, min_length=1, max_length=64)

    @model_validator(mode='after')
    def exactly_one(self):
        if (self.code is None) == (self.recovery_code is None):
            raise ValueError('Send either a code or a recovery code')
        return self


class MfaCode(BaseModel):
    """POST /me/2fa/enable and /me/2fa/disable body (F9-d S8, S9): a TOTP code or, to turn 2FA
    off, a recovery code. Its shape is checked by `app.services.mfa`."""
    code: str = Field(..., min_length=1, max_length=32)


# ============== Card copies (F13-i G5) ==============

# The synced fields the admin card editor changes that a copy can receive (never the image).
CARD_COPY_FIELDS = ('name', 'domain', 'type', 'tags', 'energy', 'power', 'might', 'ability',
                    'rarity', 'artist')


class CardCopyChange(BaseModel):
    """One fix of the base card: `field` (admin name), the value it replaced and the new one.
    `new` must pass the admin card checks (`AdminCardPatch`) and not be empty: a PATCH never
    clears a field."""
    model_config = {'extra': 'forbid'}

    field: Literal[CARD_COPY_FIELDS]
    old: Optional[StrictInt | str] = None
    new: StrictInt | str

    @model_validator(mode='after')
    def _checked_new(self):
        from pydantic import ValidationError
        from app.schemas.admin import AdminCardPatch
        try:
            patched = AdminCardPatch.model_validate({self.field: self.new})
        except ValidationError as error:
            raise ValueError(f"new: {error.errors()[0]['msg']}") from None
        value = getattr(patched, self.field)
        if value is None:
            raise ValueError('new must not be empty')
        old = '' if self.old is None else str(self.old).strip()
        if old == str(value):
            raise ValueError('new must differ from old')
        self.new = value
        return self


class CardCopyRef(BaseModel):
    """A copy of the base card, by its key."""
    model_config = {'extra': 'forbid'}

    set_id: str = Field(..., min_length=1, max_length=20)
    card_id: str = Field(..., min_length=1, max_length=10)


class AdminCardCopiesApply(BaseModel):
    """POST /admin/cards/<set>/<id>/copies/apply body (F13-i G5): the fixes of the base card and
    the copies to write them on. One change per field."""
    model_config = {'extra': 'forbid'}

    changes: List[CardCopyChange] = Field(..., min_length=1, max_length=len(CARD_COPY_FIELDS))
    copies: List[CardCopyRef] = Field(..., min_length=1, max_length=50)

    @model_validator(mode='after')
    def _one_change_per_field(self):
        fields = [change.field for change in self.changes]
        if len(set(fields)) != len(fields):
            raise ValueError('one change per field')
        return self
