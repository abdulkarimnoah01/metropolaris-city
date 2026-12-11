
# ---- Asset Library (src/metropolaris_library.py): a local catalogue of building USDs in categories, ported from Arraytron's.
# One JSON file per user (Documents/Metropolaris/library/library.json, or the folder in METROPOLARIS_LIBRARY) next to a
# thumbs/ folder. An asset is a USD file with a name, a category, a type, tags and a thumbnail; Deploy (src/metropolaris.py)
# places it by its category and type (asset_placement). No Qt here, so tests and scripts use it headless.
import json, os, re, time, uuid
LIBRARY_VERSION = 1
# 1.27 one asset standard: the category is a district (or Street Dressing / Other), the type comes from a fixed menu per
# district, free tags are labels only. Categories are fixed. Other and older categories (Uncategorized, Props, ...) are
# never placed.
DISTRICTS = ('skyscraper', 'commercial', 'residential', 'suburban', 'industrial', 'farm', 'park')
STREET, OTHER, KEYZONE = 'Street Dressing', 'Other', 'Key Zone'
CATEGORIES = tuple(d.title() for d in DISTRICTS) + (STREET, KEYZONE, OTHER)
TYPES = {'skyscraper': ('tower',), 'commercial': ('office', 'block'), 'residential': ('office', 'block'),
         'suburban': ('house',), 'industrial': ('factory',), 'farm': ('barn',),
         'park': ('tree', 'shrub', 'flower', 'grass', 'rock', 'hedge'),  # 1.37: the Vegetation layer types
         'key zone': ('sidewalk', 'road', 'curb', 'facade', 'rooftop', 'entrance', 'terrain', 'intersection', 'railway')}  # 1.39: a Key Zone layer's target (metropolaris.KZ_TARGETS)
KEYZONE_COLOR = (.95, .55, .15)
STREET_KINDS = ('tree', 'car', 'person', 'bench', 'bin', 'hydrant', 'light', 'props')
FAMILY_OF_TYPE = {'office': 'setback'}  # the generator's family of a type; other types are the family name
DEFAULT_CATEGORIES = CATEGORIES
# the district colours of the generator's ZONES (a test keeps them equal); the panel shows the node's own zone_color_<district> when it has one
DISTRICT_COLORS = {'skyscraper': (.85, .15, .35), 'commercial': (.2, .5, .95), 'residential': (.95, .85, .3), 'suburban': (.95, .7, .45),
                   'industrial': (.55, .35, .75), 'farm': (.7, .6, .3), 'park': (.15, .65, .25)}
NEUTRAL_COLOR = (.6, .6, .6)
UNCATEGORIZED = 'Uncategorized'  # the category of assets added without one (counts as Other)
FIXED = 'The built-in categories are fixed: ' + ', '.join(CATEGORIES) + ' (1.33: add your own with a name and a colour)'
USD_SUFFIXES = ('.usd', '.usda', '.usdc', '.usdz')


def library_dir():
    """The folder of the library: METROPOLARIS_LIBRARY, else Documents/Metropolaris/library."""
    return os.environ.get('METROPOLARIS_LIBRARY') or os.path.join(os.path.expanduser('~'), 'Documents', 'Metropolaris', 'library')


def library_file(folder=None):
    return os.path.join(folder or library_dir(), 'library.json')


def empty_library():
    return {'version': LIBRARY_VERSION, 'categories': list(DEFAULT_CATEGORIES), 'assets': [], 'extra_categories': [], 'extra_types': {}}


def load_library(folder=None):
    """The library as a dict. A missing file is a new library; a broken one is kept as library.json.broken and a new
    library starts, so a bad file never blocks the panel."""
    path = library_file(folder)
    if not os.path.exists(path):
        return empty_library()
    try:
        with open(path, 'r', encoding='utf8') as handle:
            data = json.load(handle)
        if not isinstance(data, dict) or not isinstance(data.get('assets'), list) or not isinstance(data.get('categories'), list):
            raise ValueError('not a Metropolaris library')
    except (ValueError, OSError):
        try:
            os.replace(path, path + '.broken')
        except OSError:
            pass
        return empty_library()
    data.setdefault('version', LIBRARY_VERSION)
    data.setdefault('extra_categories', [])  # 1.33: categories and types the user added (labels; Deploy never places them)
    data.setdefault('extra_types', {})
    return data


def save_library(data, folder=None):
    """Write the library atomically (a temp file, then a rename)."""
    folder = folder or library_dir()
    os.makedirs(folder, exist_ok=True)
    path = library_file(folder)
    with open(path + '.tmp', 'w', encoding='utf8') as handle:
        json.dump(data, handle, indent=1, sort_keys=True)
    os.replace(path + '.tmp', path)
    return path


# ---- categories
def clean_name(name):
    return re.sub(r'\s+', ' ', str(name or '')).strip()[:40]


def all_categories(data):
    """1.33: the built-in categories, then the ones the user added (in the order added)."""
    return list(CATEGORIES) + [c['name'] for c in data.get('extra_categories', ())]


def category_name(name, data=None):
    """The category a name stands for (any case), or None. With the library `data`, the categories added to it count too."""
    name = clean_name(name).lower()
    return next((c for c in (all_categories(data) if data else CATEGORIES) if c.lower() == name), None)


def category_color(name, data=None):
    """1.33: the colour (r, g, b) of a category: its district colour, the colour it was added with, else grey."""
    found = category_name(name, data)
    if found and found.lower() in DISTRICT_COLORS:
        return tuple(DISTRICT_COLORS[found.lower()])
    if found == KEYZONE:
        return KEYZONE_COLOR
    for c in (data or {}).get('extra_categories', ()):
        if c['name'] == found:
            return tuple(c['color'])
    return NEUTRAL_COLOR


def allowed_types(category, data=None):
    """The types (district) or kinds (Street Dressing) a category allows, plus the ones added to the library `data` (1.33);
    () for Other and older categories."""
    category = category_name(category, data)
    if not category:
        return ()
    base = STREET_KINDS if category == STREET else TYPES.get(category.lower(), ())
    return base + tuple(t for t in (data or {}).get('extra_types', {}).get(category.lower(), ()) if t not in base)


def asset_placement(asset):
    """Where Deploy places an asset: (district, type), ('street', kind) or (None, None) for Other and older categories.
    The type is the asset's 'type'; without one, the first older tag the category allows (setback reads as office).
    A Park asset without a type is a park tree (1.37: its type picks the Vegetation layer). The type is None while none is set."""
    category = category_name(asset.get('category'))
    if category in (None, OTHER):
        return None, None
    where = 'street' if category == STREET else category.lower()
    if where == 'park':
        return 'park', asset.get('type') if asset.get('type') in TYPES['park'] else 'tree'
    if where == 'key zone':  # 1.39: kz_<target>: the Key Zone layers whose assets name that target
        return 'keyzone', asset.get('type') if asset.get('type') in TYPES['key zone'] else 'terrain'
    allowed = allowed_types(category)
    typ = asset.get('type')
    if typ not in allowed:
        typ = next((t for t in ('office' if t == 'setback' else t for t in asset.get('tags', ())) if t in allowed), None)
    return where, typ


def add_category(data, name, color=NEUTRAL_COLOR):
    """1.33: add a category (a label with a colour; Deploy never places it). ValueError, nothing changed, for an empty name or
    one equal (any case) to a built-in, an added or the Uncategorized category."""
    name = clean_name(name)
    if not name:
        raise ValueError('A category needs a name')
    if name.lower() == UNCATEGORIZED.lower() or category_name(name, data):
        raise ValueError('The category %s exists' % name)
    data.setdefault('extra_categories', []).append({'name': name, 'color': [min(1.0, max(0.0, float(c))) for c in color][:3]})
    return name


def add_type(data, category, name):
    """1.33: add a type (a label; Deploy matches the built-in types only) to a category. Returns the type, lower case.
    ValueError, nothing changed, for an unknown category, an empty name or a type the category already allows."""
    found = category_name(category, data)
    typ = clean_name(name).lower()
    if not found:
        raise ValueError('Unknown category %r' % category)
    if not typ:
        raise ValueError('A type needs a name')
    if typ in allowed_types(found, data):
        raise ValueError('%s already takes the type %s' % (found, typ))
    data.setdefault('extra_types', {}).setdefault(found.lower(), []).append(typ)
    return typ


def rename_category(data, old, new):
    raise ValueError(FIXED)


def delete_category(data, name):
    raise ValueError(FIXED)


def _category_for(name, current=None, data=None):
    """The stored category for a requested one: a built-in or added category, Uncategorized, or the asset's own older value."""
    found = category_name(name, data)
    if found:
        return found
    if clean_name(name).lower() == UNCATEGORIZED.lower():
        return UNCATEGORIZED
    if current is not None and name == current:
        return current
    raise ValueError('%s (not %r)' % (FIXED, name))


# ---- assets
def add_asset(data, file_path, name=None, category=None, tags=(), thumb='', source='file', suggest=None):
    """Add an asset; the same file is never added twice (the existing entry is returned, its category updated when one is given).
    suggest(file, name) -> tags (the city HDA's suggest_tags) adds the tags its name implies (tree, car, house, ...)."""
    file_path = str(file_path).replace('\\', '/')
    category = _category_for(category, None, data) if category else None
    for asset in data['assets']:
        if asset['file'] == file_path:
            if category:
                set_asset(data, asset['id'], category=category)
            return asset
    if suggest:
        tags = list(tags) + list(suggest(file_path, name or ''))
    asset = {'id': uuid.uuid4().hex[:12], 'name': clean_name(name) or os.path.splitext(os.path.basename(file_path))[0],
             'category': category or UNCATEGORIZED, 'file': file_path,
             'tags': sorted({clean_name(t).lower() for t in tags if clean_name(t)}), 'thumb': thumb or '', 'source': source,
             'added': int(time.time())}
    data['assets'].append(asset)
    return asset


def find_asset(data, asset_id):
    return next((a for a in data['assets'] if a['id'] == asset_id), None)


def remove_asset(data, asset_id, folder=None):
    """Remove an asset from the library and its stored thumbnail; the USD file is never deleted."""
    asset = find_asset(data, asset_id)
    if asset is None:
        return False
    data['assets'].remove(asset)
    if asset.get('thumb') and not os.path.isabs(asset['thumb']):
        try:
            os.remove(os.path.join(folder or library_dir(), asset['thumb']))
        except OSError:
            pass
    return True


def set_asset(data, asset_id, **changes):
    """Change an asset's category, name, tags, and (1.23 Blueprint Assets) frontage (metres of street front; 0 = its
    width), corner (it suits a corner lot) and entrance ('front', or 'side': the door is on its +X side). Defaults are
    not stored. 1.27: category is one of CATEGORIES (or the asset's own older value), type one its category allows
    ('' clears it); a category change drops a type the new category does not allow. ValueError for a negative frontage,
    another entrance, category or type; nothing changes then."""
    asset = find_asset(data, asset_id)
    if asset is None:
        return False
    if 'frontage' in changes and not float(changes['frontage'] or 0) >= 0:
        raise ValueError('A frontage is 0 (the asset width) or more metres')
    if changes.get('entrance', 'front') not in ('front', 'side'):
        raise ValueError('An entrance is front or side, not %r' % changes['entrance'])
    category = _category_for(changes['category'], asset.get('category'), data) if changes.get('category') else (
        UNCATEGORIZED if 'category' in changes else asset.get('category'))
    typ = clean_name(changes['type']).lower() if 'type' in changes else asset.get('type')
    if 'type' in changes and typ and typ not in allowed_types(category, data):
        raise ValueError('%s takes the types %s, not %r' % (category, ', '.join(allowed_types(category, data)) or 'none', typ))
    if typ and typ in allowed_types(category, data):
        asset['type'] = typ
    else:
        asset.pop('type', None)
    for key, value in (('frontage', float(changes.get('frontage') or 0)), ('corner', bool(changes.get('corner'))),
                       ('entrance', changes.get('entrance', 'front'))):
        if key in changes:
            if value and value != 'front':
                asset[key] = value
            else:
                asset.pop(key, None)
    if 'category' in changes:
        asset['category'] = category
    if 'name' in changes and clean_name(changes['name']):
        asset['name'] = clean_name(changes['name'])
    if 'tags' in changes:
        asset['tags'] = sorted({clean_name(t).lower() for t in changes['tags'] if clean_name(t)})
    return True


def set_assets(data, ids, category=None, type=None):
    """1.33: set the category and / or the type of many assets at once. The category is checked first (ValueError, nothing
    changes); a category change drops a type the new category does not allow; a type a row's category does not allow skips
    that row only. Returns {'changed': rows changed, 'skipped': ids of the rows that did not take the type}."""
    if category is not None:
        category = _category_for(category, None, data)
    changed, skipped = 0, []
    for asset_id in ids:
        if find_asset(data, asset_id) is None:
            continue
        did = category is not None and set_asset(data, asset_id, category=category)
        if type is not None:
            try:
                did = set_asset(data, asset_id, type=type) or did
            except ValueError:
                skipped.append(asset_id)
        changed += bool(did)
    return {'changed': changed, 'skipped': skipped}


def common_types(data, assets):
    """1.34: the types (kinds) every one of `assets` allows: what the Type menu above the table offers for the selection.
    [] for no assets, or when their categories share none."""
    lists = [allowed_types(a.get('category'), data) for a in assets]
    if not lists:
        return []
    return [t for t in lists[0] if all(t in other for other in lists[1:])]


def query_assets(data, category=None, text=''):
    """Assets of one category (None = all) whose name, tags or file name hold every word of the search text, by name."""
    words = [w for w in re.split(r'\s+', str(text or '').lower()) if w]
    found = []
    for asset in data['assets']:
        if category and asset.get('category') != category:
            continue
        hay = ' '.join([asset['name'], ' '.join(asset.get('tags', ())), os.path.basename(asset['file'])]).lower()
        if all(w in hay for w in words):
            found.append(asset)
    return sorted(found, key=lambda a: a['name'].lower())


# ---- importing
def save_thumbnail(data_bytes, asset_id, folder=None):
    """Store thumbnail image bytes as thumbs/<id>.png (or .jpg by content) and return the relative path."""
    if not data_bytes:
        return ''
    folder = folder or library_dir()
    os.makedirs(os.path.join(folder, 'thumbs'), exist_ok=True)
    relative = 'thumbs/%s%s' % (asset_id, '.png' if bytes(data_bytes[:4]) == b'\x89PNG' else '.jpg')
    with open(os.path.join(folder, relative), 'wb') as handle:
        handle.write(bytes(data_bytes))
    return relative


def expand_path(path):
    "One path with variables such as HFS expanded (Houdini's own expansion when it runs, else the environment's)."
    path = str(path)
    if '$' not in path:
        return path
    try:
        import hou
        return hou.text.expandString(path)
    except Exception:
        return os.path.expandvars(path)


def gallery_assets(source):
    """The USD assets of an Asset Gallery data source (hou.ui.sharedAssetGalleryDataSource or a stand-in with
    itemIds / filePath / label / thumbnail / tags) as dicts. Items that are not USD files are skipped."""
    found = []
    for item in source.itemIds():
        try:
            path = source.filePath(item)
        except Exception:
            continue
        if not path or not str(path).lower().endswith(USD_SUFFIXES):
            continue
        path = expand_path(path)  # the gallery's own assets sit under $HFS
        try:
            thumb = source.thumbnail(item)
        except Exception:
            thumb = b''
        try:
            tags = list(source.tags(item))
        except Exception:
            tags = []
        found.append({'id': item, 'name': source.label(item) or os.path.splitext(os.path.basename(path))[0],
                      'file': str(path).replace('\\', '/'), 'tags': tags, 'thumb': thumb})
    return found


def import_gallery(data, source, item_ids=None, category=None, folder=None, suggest=None):
    """Add Asset Gallery items (all, or the given ids) under a category. Returns the added or updated assets."""
    out = []
    for item in gallery_assets(source):
        if item_ids is not None and item['id'] not in item_ids:
            continue
        asset = add_asset(data, item['file'], name=item['name'], category=category, tags=item['tags'], source='gallery', suggest=suggest)
        if item['thumb'] and not asset.get('thumb'):
            asset['thumb'] = save_thumbnail(item['thumb'], asset['id'], folder)
        out.append(asset)
    return out


def usd_files_in(folder):
    found = []
    for root, dirs, files in os.walk(folder):
        dirs.sort()
        found += [os.path.join(root, n).replace('\\', '/') for n in sorted(files) if n.lower().endswith(USD_SUFFIXES)]
    return found


def import_files(data, paths, category=None, suggest=None):
    """Add USD files, or every USD file under a folder; the name is the file name."""
    out = []
    for path in paths:
        files = usd_files_in(path) if os.path.isdir(path) else ([path] if str(path).lower().endswith(USD_SUFFIXES) else [])
        out += [add_asset(data, f, category=category, suggest=suggest) for f in files]
    return out

