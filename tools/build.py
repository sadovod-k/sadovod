#!/usr/bin/env python3
"""Сборка сайта: проверка данных -> dist/site (для публикации) и dist/single (один файл) -> zip."""
import json, os, re, shutil, sys, hashlib, zipfile, datetime
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from validate import validate, load_all, ROOT
import commons

LOADER = """let VARIETIES = [];
const DATA_FILES = ['data/apple.json', 'data/pear.json', 'data/ornamental.json', 'data/grape.json', 'data/stone.json'];
async function loadVarieties(){
  try {
    const parts = await Promise.all(DATA_FILES.map(f => fetch(f, {cache:'no-cache'}).then(r => { if(!r.ok) throw new Error(f); return r.json(); })));
    VARIETIES = parts.flat();
    try { localStorage.setItem('sad-data', JSON.stringify(VARIETIES)); } catch(e) {}
  } catch(err) {
    let saved = null;
    try { saved = JSON.parse(localStorage.getItem('sad-data') || 'null'); } catch(e) {}
    if(saved && saved.length) VARIETIES = saved; else throw err;
  }
}"""
START_LOADER = """loadVarieties().then(() => render()).catch(() => {
  document.getElementById('app').innerHTML = '<div class="view"><p class="empty">Не удалось загрузить данные. Проверьте интернет и откройте приложение снова.</p></div>';
});"""


def _b64(data, mime='image/webp'):
    import base64
    return 'data:' + mime + ';base64,' + base64.b64encode(data).decode()

def tiny_blur(path, soft=False):
    """Крошечная картинка (24 пикселя): растянутая на экран, она даёт мягкий размытый фон без тяжёлого фильтра.
    soft=True — для фото «целиком» (виноград, декоративные): узкое вертикальное фото иначе даёт на фоне полосы,
    поэтому его сильнее размываем и чуть приглушаем контраст."""
    from PIL import Image, ImageFilter, ImageEnhance
    import io
    im = Image.open(path).convert('RGB'); w = 24; h = max(1, round(im.size[1] * w / im.size[0]))
    if soft:
        sw, sh = 72, max(1, round(im.size[1] * 72 / im.size[0]))
        small = im.resize((sw, sh), Image.LANCZOS).filter(ImageFilter.GaussianBlur(14))
        small = ImageEnhance.Contrast(small).enhance(0.75)
        out = small.resize((w, h), Image.LANCZOS)
    else:
        out = im.resize((w, h), Image.LANCZOS)
    buf = io.BytesIO(); out.save(buf, 'WEBP', quality=40, method=6)
    return _b64(buf.getvalue())

def shrink(path, width, quality):
    """Уменьшенная копия фото для предпросмотра в чате (быстрее открывается)."""
    from PIL import Image
    import io
    im = Image.open(path).convert('RGB')
    if im.size[0] > width: im = im.resize((width, round(im.size[1] * width / im.size[0])), Image.LANCZOS)
    buf = io.BytesIO(); im.save(buf, 'WEBP', quality=quality, method=6)
    return _b64(buf.getvalue())

def fit_square(im, size):
    """Квадратная миниатюра без обрезки: фото целиком по центру, вокруг его же размытая и чуть затемнённая копия."""
    from PIL import Image, ImageOps, ImageFilter, ImageEnhance
    bg = ImageOps.fit(im, (size, size), Image.LANCZOS).filter(ImageFilter.GaussianBlur(size // 10))
    bg = ImageEnhance.Brightness(bg).enhance(0.8)
    fg = im.copy(); fg.thumbnail((size, size), Image.LANCZOS)
    bg.paste(fg, ((size - fg.width) // 2, (size - fg.height) // 2))
    return bg

FONT_URLS = {   # шрифт Manrope (лицензия SIL OFL 1.1): кладётся в сайт, чтобы работал без интернета
    'Manrope.ttf': 'https://github.com/google/fonts/raw/main/ofl/manrope/Manrope%5Bwght%5D.ttf',
    'OFL.txt': 'https://github.com/google/fonts/raw/main/ofl/manrope/OFL.txt',
}

def add_fonts(site):
    """Копирует шрифт из static/fonts, а если его там нет, скачивает с GitHub (Google Fonts).
    Не скачался — не страшно: приложение возьмёт системный шрифт телефона."""
    import urllib.request
    dst = os.path.join(site, 'fonts'); os.makedirs(dst, exist_ok=True)
    local = os.path.join(ROOT, 'static', 'fonts')
    for name, url in FONT_URLS.items():
        src = os.path.join(local, name)
        if os.path.exists(src):
            shutil.copy(src, os.path.join(dst, name)); continue
        if os.environ.get('SADOVOD_OFFLINE') == '1':
            print('  предупреждение: шрифт %s не скачан (режим без сети), будет системный шрифт' % name); continue
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'sadovod-build/1.0'})
            with urllib.request.urlopen(req, timeout=40) as r: data = r.read()
            open(os.path.join(dst, name), 'wb').write(data)
            print('  шрифт: %s скачан (%d КБ)' % (name, len(data) // 1024))
        except Exception as e:
            print('  предупреждение: шрифт %s не скачался (%s), будет системный шрифт' % (name, e))
    if not os.listdir(dst): os.rmdir(dst)

def add_thumbs(items, site):
    """Маленькая копия главного фото (240x180) для строк списка: телефон рисует её мгновенно, большое фото только в карточке."""
    from PIL import Image, ImageOps
    for v in items:
        img = v.get('image', '')
        if not img or img.startswith(('http', 'data:')): continue
        src = os.path.join(site, img)
        if not os.path.exists(src): continue
        rel = 'photos/s-' + os.path.splitext(os.path.basename(img))[0] + '.webp'
        if v.get('imageFit'):
            im = fit_square(Image.open(src).convert('RGB'), 240)   # фото «целиком»: в квадрате видно всё, по краям размытый фон
        else:
            im = ImageOps.fit(Image.open(src).convert('RGB'), (240, 180), Image.LANCZOS)
        im.save(os.path.join(site, rel), 'WEBP', quality=72, method=6)
        v['thumb'] = rel

def add_blur(items, base=None):
    base = base or ROOT
    for v in items:
        img = v.get('image', '')
        if v.get('imageFull'): continue            # документальное фото (стол, цветовая шкала): фон из него не делаем
        path = os.path.join(base, img) if img and not img.startswith(('http', 'data:')) else ''
        if path and os.path.exists(path): v['imageBlur'] = tiny_blur(path, soft=bool(v.get('imageFit')))

def main():
    errors, warnings = validate()
    for w in warnings: print('  предупреждение:', w)
    if errors:
        for e in errors: print('  ОШИБКА:', e)
        print('Сборка остановлена: исправьте ошибки.'); sys.exit(1)

    items = [v for _, v in load_all()]
    template = open(os.path.join(ROOT, 'app/template.html'), encoding='utf-8').read()
    hasher = hashlib.sha1((json.dumps(items, ensure_ascii=False, sort_keys=True) + template + open(os.path.join(ROOT, 'static/sw.template.js'), encoding='utf-8').read()).encode())
    pdir = os.path.join(ROOT, 'photos')
    if os.path.isdir(pdir):          # новое или заменённое фото меняет версию, и телефоны скачают его при следующем открытии
        for fname in sorted(os.listdir(pdir)):
            hasher.update(fname.encode()); hasher.update(open(os.path.join(pdir, fname), 'rb').read())
    hasher.update(open(os.path.join(ROOT, 'tools/commons.py'), 'rb').read())
    for fname in sorted(os.listdir(os.path.join(ROOT, 'static/icons'))):         # новая иконка тоже обновляет приложение
        hasher.update(fname.encode()); hasher.update(open(os.path.join(ROOT, 'static/icons', fname), 'rb').read())
    hasher.update(open(os.path.join(ROOT, 'static/apple-touch-icon.png'), 'rb').read())
    cdir = os.path.join(ROOT, 'commons-src')
    if os.path.isdir(cdir):
        for fname in sorted(os.listdir(cdir)):
            hasher.update(fname.encode()); hasher.update(open(os.path.join(cdir, fname), 'rb').read())
    data_hash = hasher.hexdigest()[:8]

    # контрольные суммы входных файлов: если версия на сайте не совпадает с ожидаемой, по ним видно, какой файл отличается
    def _h(data):
        return hashlib.sha1(data if isinstance(data, bytes) else data.encode()).hexdigest()[:8]
    print('  контрольные суммы файлов (для сверки версий):')
    for fname in sorted(os.listdir(os.path.join(ROOT, 'data'))):
        arr = json.load(open(os.path.join(ROOT, 'data', fname), encoding='utf-8'))
        print('    data/%s  %s' % (fname, _h(json.dumps(arr, ensure_ascii=False, sort_keys=True))))
    print('    app/template.html  ' + _h(template))
    print('    static/sw.template.js  ' + _h(open(os.path.join(ROOT, 'static/sw.template.js'), encoding='utf-8').read()))
    if os.path.isdir(pdir):
        for fname in sorted(os.listdir(pdir)):
            print('    photos/%s  %s' % (fname, _h(open(os.path.join(pdir, fname), 'rb').read())))

    dist = os.path.join(ROOT, 'dist')
    shutil.rmtree(dist, ignore_errors=True)
    site, single = os.path.join(dist, 'site'), os.path.join(dist, 'single')
    for d in (site, single): os.makedirs(d)

    # 1) сайт: данные отдельными файлами
    # номер версии = номер сборки на GitHub (растёт с каждой загрузкой); код в конце нужен для сверки файлов
    run = os.environ.get('GITHUB_RUN_NUMBER', '')
    version_label = ('%s от ' % run if run else '') + datetime.date.today().strftime('%d.%m.%Y') + ' · код ' + data_hash
    html = template.replace('@@VERSION_LABEL@@', version_label).replace('/*@@VARIETIES@@*/', LOADER).replace('/*@@START@@*/', START_LOADER)
    open(os.path.join(site, 'index.html'), 'w', encoding='utf-8').write(html)
    if os.path.isdir(os.path.join(ROOT, 'photos')):
        shutil.copytree(os.path.join(ROOT, 'photos'), os.path.join(site, 'photos'))
    shutil.copytree(os.path.join(ROOT, 'data'), os.path.join(site, 'data'))
    for fname in os.listdir(os.path.join(site, 'data')):
        fpath = os.path.join(site, 'data', fname); arr = json.load(open(fpath, encoding='utf-8'))
        commons.localize(arr, site, ROOT)          # фото с Викисклада скачиваются сюда, чтобы работали без интернета
        add_blur(arr, base=site)
        add_thumbs(arr, site)
        json.dump(arr, open(fpath, 'w', encoding='utf-8'), ensure_ascii=False)
    shutil.copytree(os.path.join(ROOT, 'static/icons'), os.path.join(site, 'icons'))
    shutil.copy(os.path.join(ROOT, 'static/apple-touch-icon.png'), os.path.join(site, 'apple-touch-icon.png'))
    for f in ('manifest.webmanifest', '_headers'):
        shutil.copy(os.path.join(ROOT, 'static', f), os.path.join(site, f))
    add_fonts(site)
    app_files = ['./', 'index.html', 'manifest.webmanifest', 'apple-touch-icon.png']
    for sub in ('icons', 'data', 'photos', 'fonts'):
        d = os.path.join(site, sub)
        if os.path.isdir(d): app_files += [sub + '/' + f for f in sorted(os.listdir(d))]
    # контрольная сумма каждого фото: телефон перекачивает только новые и изменённые фото
    photo_hashes = {}
    if os.path.isdir(os.path.join(site, 'photos')):
        for f in sorted(os.listdir(os.path.join(site, 'photos'))):
            photo_hashes['photos/' + f] = _h(open(os.path.join(site, 'photos', f), 'rb').read())
    sw = open(os.path.join(ROOT, 'static/sw.template.js'), encoding='utf-8').read().replace('@@VERSION@@', data_hash).replace('@@APP_FILES@@', json.dumps(app_files, ensure_ascii=False)).replace('@@PHOTO_HASHES@@', json.dumps(photo_hashes))
    open(os.path.join(site, 'sw.js'), 'w', encoding='utf-8').write(sw)

    # 2) один файл: данные внутри (для проверки и работы без сервера); фото из папки не вшиваются
    import base64, copy
    items_single = copy.deepcopy(items)
    with_photos = os.environ.get('SADOVOD_PREVIEW_PHOTOS') == '1'
    if with_photos:
        add_blur(items_single)
        for v in items_single:       # предпросмотр с фото (нужен для проверок): фото уменьшены и вшиты в файл
            img = v.get('image', '')
            path = os.path.join(ROOT, img) if img and not img.startswith(('http', 'data:')) else ''
            if path and os.path.exists(path):
                v['image'] = shrink(path, 480, 45)
    else:
        for v in items_single:       # лёгкий предпросмотр в чате: без фото
            for k in ('image', 'imageCredit', 'imageSource', 'commons', 'gallery'): v.pop(k, None)
    single_tpl = template.replace('@@VERSION_LABEL@@', 'тестовая сборка')
    if with_photos:
        for fname in os.listdir(os.path.join(ROOT, 'photos')):
            if fname.startswith('cat-'):
                single_tpl = single_tpl.replace('photos/' + fname, shrink(os.path.join(ROOT, 'photos', fname), 400, 45))
    else:
        single_tpl = re.sub(r"const CAT_PHOTOS = \{.*?\};", "const CAT_PHOTOS = {};", single_tpl, count=1, flags=re.S)
    inline = 'const VARIETIES = ' + json.dumps(items_single, ensure_ascii=False) + ';'
    open(os.path.join(single, 'index.html'), 'w', encoding='utf-8').write(
        single_tpl.replace('/*@@VARIETIES@@*/', inline).replace('/*@@START@@*/', 'render();'))

    if os.environ.get('SADOVOD_PREVIEW_PHOTOS') == '1' and os.path.isdir(os.path.join(ROOT, 'photos')):
        shutil.copytree(os.path.join(ROOT, 'photos'), os.path.join(single, 'photos'))

    # 3) архив для Netlify
    zpath = os.path.join(dist, 'sadovod-site.zip')
    with zipfile.ZipFile(zpath, 'w', zipfile.ZIP_DEFLATED) as z:
        for root, _, files in os.walk(site):
            for f in files:
                p = os.path.join(root, f); z.write(p, os.path.relpath(p, site))
    print(f'Готово: {len(items)} сортов, версия данных {data_hash}, архив {os.path.getsize(zpath)//1024} КБ.')

if __name__ == '__main__':
    main()
