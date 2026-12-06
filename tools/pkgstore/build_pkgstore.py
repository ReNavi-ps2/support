#!/usr/bin/env python3
"""
build_pkgstore.py — канал «PKG Catalog»: страница меню скачивания пакетов из каталога.

  python3 tools/pkgstore/build_pkgstore.py [--catalog FILE] [--out DIR] [--base-url URL]
  python3 tools/pkgstore/build_pkgstore.py --public --out release/github/pkg-catalog

Читает tools/pkgstore/catalog.json, пишет в channels/pkgstore/:
  pkgmenu.xml   страница (скрипт pkgmenu, ITEM_LIST с <DNAS_Download_nokey> на каждый пакет)
  pkgmenu.amx   скрипт меню (tools/pkgstore/pkgmenu.sma, Small 2.1.0 из open-bn: tools/small/sc.sh)
  img/          иконки и картинки (обрезка и уменьшение — sips)
Пакеты лежат в channels/pkgstore/pkg/ (имя — поле "pkg", по умолчанию <id>.pkg). Пункт без
файла попадает в меню заглушкой: без <DNAS_Download_nokey>, с пометкой "missing".

Метаданные: database/info_sys_database.csv (info.sys установленных разделов: имя раздела
pat_name, дата, издатель, жанр, описание) → заголовок PKG (TRYDLCont: title_sub_id, издатель,
дата; dldata_size — размер файла); издатель: info.sys → каталог → заголовок, латиница важнее. Каталог переопределяет только то, что
задано в нём явно (английские title/name/genre/desc, pat_name). inst_size и pat_size нет ни в
пакете, ни в info.sys — их пишут в каталог. Пути картинок — от server/.
--base-url: абсолютный адрес для cref и картинок загрузки (если пакеты лежат на другом сервере).
--public: сайт для публикации (GitHub Pages, §191): в pkg/ копируются только пакеты с "public": true
из channels/pkgstore/pkg/, остальные пункты — заглушки без картинок; фон (текстура Sony) не кладётся.
"""

import argparse
import csv
import json
import os
import shutil
import struct
import subprocess
import sys
import zlib
from xml.sax.saxutils import escape, quoteattr

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.dirname(os.path.dirname(HERE))

# Панель справа: ширина текста 224 px, кегли стилей как в pkgmenu.sma (STYLE_SIZE)
PANEL_W = 224
STYLE_SIZE = {0: 14, 1: 17, 2: 13, 3: 13}
PANEL_H = 156               # от LINES_Y до подсказки кнопок внизу
NAME_EM = 12.0              # подпись в списке: 20 px в фокусе, до картинки ~240 px


def read_pkg(path):
    with open(path, 'rb') as f:
        h = f.read(0x440)
    if h[:9] != b'TRYDLCont':
        raise SystemExit(f'{path}: не PKG (нет TRYDLCont)')

    def s(off, size):
        return h[off:off + size].split(b'\0')[0].decode('utf-8', 'replace')

    date_dev = s(0x338, 0x88)
    return {
        'version': s(0x0c, 4),
        'title': s(0x38, 0x200),
        'title_id': s(0x238, 0x80),
        'title_sub_id': s(0x2b8, 0x80),
        'date': date_dev[:8],
        'developer': date_dev[8:],
        'publisher': s(0x3c0, 0x80),
        'size': os.path.getsize(path),
    }


def load_infodb(path):
    """title_id → строка info.sys; раздел PP. предпочтительнее PC. (патчи, дополнения)."""
    db = {}
    if not os.path.isfile(path):
        return db
    with open(path, encoding='utf-8-sig') as f:
        for r in csv.DictReader(f):
            tid = r['title_id']
            if tid not in db or (r['partition_name'].startswith('PP.') and not db[tid]['partition_name'].startswith('PP.')):
                db[tid] = r
    return db


def note_lines(note):
    """Описание из info.sys: переводы строк записаны как \\n или ¥n."""
    text = note.replace('¥n', '\n').replace('\\n', '\n')
    return [s.strip(' \u3000') for s in text.split('\n')]


def ymd(d):
    return f'{d[:4]}-{d[4:6]}-{d[6:8]}' if len(d) == 8 and d.isdigit() and d != '00000000' else ''


def em(text):
    """Ширина в кеглях для шрифта bn (замерено по снимку экрана PCSX2)."""
    w = 0.0
    for ch in text:
        o = ord(ch)
        if o >= 0x2e80 or 0xff00 <= o <= 0xffef:
            w += 1.0
        elif ch == ' ':
            w += 0.35
        elif ch.isupper() or ch.isdigit():
            w += 0.72
        elif ch.isalpha():
            w += 0.6
        else:
            w += 0.4
    return w


def wrap(text, width):
    """Перенос по словам (пробелам), CJK — по символам."""
    lines, cur = [], ''
    for word in text.replace('　', ' ').split(' '):
        cand = (cur + ' ' + word) if cur else word
        if em(cand) <= width:
            cur = cand
            continue
        if cur:
            lines.append(cur)
        cur = ''
        for ch in word:
            if em(cur + ch) > width:
                lines.append(cur)
                cur = ''
            cur += ch
    if cur:
        lines.append(cur)
    return lines


def pack(parts, width):
    """Части через « · », строка переносится только между частями."""
    lines = []
    for p in filter(None, parts):
        if lines and em(lines[-1] + ' · ' + p) <= width:
            lines[-1] += ' · ' + p
        else:
            lines.append(p)
    return lines


def mb(n):
    return f'{n / 1048576:.1f} MB'


def png_default_thumb(path, size=64):
    """Картинка «коробка» для пакетов без IMAGE (без Pillow)."""
    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            edge = min(x, y, size - 1 - x, size - 1 - y)
            if edge < 3:
                px = (40, 60, 110, 255)
            elif abs(x - size // 2) < 5 or abs(y - size // 3) < 3:
                px = (230, 190, 90, 255)
            else:
                px = (60, 90, 120 + y * 80 // size, 255)
            row += bytes(px)
        rows.append(bytes(row))

    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)

    with open(path, 'wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', size, size, 8, 6, 0, 0, 0))
                + chunk(b'IDAT', zlib.compress(b''.join(rows), 9)) + chunk(b'IEND', b''))


def make_image(src, dst, crop=None, maxsize=None):
    """Копия картинки, с обрезкой [x, y, w, h] и уменьшением по длинной стороне (sips; .tm2 — как есть)."""
    if not crop and not maxsize or src.lower().endswith('.tm2'):
        shutil.copyfile(src, dst)
        return
    cmd = ['sips', '-s', 'format', 'png' if dst.endswith('.png') else 'jpeg']
    if crop:
        x, y, w, h = crop
        cmd += ['--cropOffset', str(y), str(x), '-c', str(h), str(w)]
    subprocess.run(cmd + [src, '--out', dst], check=True, stdout=subprocess.DEVNULL)
    if maxsize:
        info = subprocess.run(['sips', '-g', 'pixelWidth', '-g', 'pixelHeight', dst], check=True,
                              capture_output=True, text=True).stdout.split()
        if max(int(info[-3]), int(info[-1])) > maxsize:     # только уменьшать
            subprocess.run(['sips', '-Z', str(maxsize), dst], check=True, stdout=subprocess.DEVNULL)


def item_image(it, out, tid):
    if not it.get('image'):
        return None
    image = f'img/{tid}{os.path.splitext(it["image"])[1].lower()}'
    make_image(os.path.join(SERVER, it['image']), os.path.join(out, image))
    return image


def publish_pkgs(cat, out):
    """--public: в out/pkg/ — только пакеты с "public": true (контент Sony не публикуется)."""
    src, dst = os.path.join(SERVER, 'channels', 'pkgstore', 'pkg'), os.path.join(out, 'pkg')
    keep = {it.get('pkg') or it['id'] + '.pkg' for it in cat['items'] if it.get('public')}
    shutil.rmtree(dst, ignore_errors=True)
    os.makedirs(dst)
    for name in sorted(keep):
        shutil.copyfile(os.path.join(src, name), os.path.join(dst, name))
        if os.path.getsize(os.path.join(dst, name)) >= 100 << 20:
            raise SystemExit(f'{name}: 100 МБ и больше — GitHub такой файл не примет')


def build(cat, out, base_url, infodb, public=False):
    shutil.rmtree(os.path.join(out, 'img'), ignore_errors=True)    # картинки пересобираются целиком
    os.makedirs(os.path.join(out, 'img'))
    if public:
        publish_pkgs(cat, out)
    os.makedirs(os.path.join(out, 'pkg'), exist_ok=True)
    default_thumb = 'img/default_thumb.png'     # картинка экрана загрузки для пакета без IMAGE
    png_default_thumb(os.path.join(out, default_thumb))

    def url(p):
        return base_url.rstrip('/') + '/' + p if base_url else p

    x = ['<?xml version="1.0" encoding="UTF-8"?>',
         # PSML 1.1: страница 1.0 принимает только AMX v5, а Small 2.1.0 из open-bn даёт v6 (§173)
         '<RESOURCE version="1.1" xmlns="http://www.scei.co.jp/bn/2002/">',
         '\t<SCRIPT id="main" src="pkgmenu.amx" type="binary/small" />',
         f'\t<TEXT id="title">{escape(cat["title"])}</TEXT>',
         f'\t<TEXT id="empty">{escape(cat.get("empty", ""))}</TEXT>']
    if cat.get('bg') and not public:
        ext = os.path.splitext(cat['bg'])[1]
        make_image(os.path.join(SERVER, cat['bg']), os.path.join(out, 'img', 'bg' + ext))
        x.append(f'\t<BG>img/bg{ext}</BG>')
    if cat.get('back'):
        x.append(f'\t<LINK id="back" args={quoteattr(cat.get("back_args", ""))}>{escape(cat["back"])}</LINK>')
    x.append('\t<ITEM_LIST>')

    report = []
    for n, it in enumerate(cat['items']):
        tid = it['id']
        pkg_name = it.get('pkg') or tid + '.pkg'
        path = os.path.join(out, 'pkg', pkg_name)
        h = read_pkg(path) if os.path.isfile(path) else None
        if h and h['title_id'] != tid:
            print(f'внимание: {pkg_name}: в заголовке {h["title_id"]}, в каталоге {tid}', file=sys.stderr)
        if h:
            for key in ('inst_size', 'pat_size'):
                if not it.get(key):
                    raise SystemExit(f'{tid}: в каталоге нет {key}')
        image = item_image(it, out, tid) if h or not public else None
        db = infodb.get(tid, {})
        pat_name = it.get('pat_name') or db.get('partition_name') or 'PP.' + tid
        if it.get('pat_name') and db.get('partition_name') and it['pat_name'] != db['partition_name']:
            print(f'внимание: {tid}: pat_name {it["pat_name"]}, в info.sys {db["partition_name"]}', file=sys.stderr)
        # в info.sys бывает японское имя (コナミ株式会社) — для английского меню берём первое латиницей
        pubs = [db.get('publisher_id', ''), it.get('publisher', ''), h['publisher'] if h else '']
        publisher = next((p for p in pubs if p and p.isascii()), next((p for p in pubs if p), ''))
        date = ymd(db.get('release_date', '')) or (ymd(h['date']) if h else '')
        genre = it.get('genre') or db.get('genre', '')
        desc = it['desc'] if 'desc' in it else note_lines(db.get('note', ''))

        title = it.get('title') or db.get('title') or (h['title'] if h else tid)
        name = it.get('name') or title
        if em(name) > NAME_EM:
            print(f'внимание: {tid}: подпись «{name}» ({em(name):.1f} em) длиннее {NAME_EM} em', file=sys.stderr)

        def lines_of(style, text):
            return [(style, s) for s in wrap(text, PANEL_W / STYLE_SIZE[style])]

        lines = lines_of(1, title)
        lines += [(2, t) for t in pack([tid, mb(h['size']) if h else '', date, publisher, genre],
                                       PANEL_W / STYLE_SIZE[2])]
        if not h:
            lines += lines_of(3, cat.get('missing', 'not available'))
        for para in desc:
            lines += lines_of(0, para) if para else [(0, '')]
        height = sum(STYLE_SIZE[s] + 3 for s, _ in lines)
        if len(lines) > 10 or height > PANEL_H:
            print(f'внимание: {tid}: {len(lines)} строк панели, {height} px из {PANEL_H}', file=sys.stderr)

        x += [f'\t\t<ITEM id="{n}">',
              f'\t\t\t<NAME>{escape(name)}</NAME>']
        if image:
            x.append(f'\t\t\t<IMAGE>{image}</IMAGE>')
        x.append('\t\t\t<INFO>')
        x += [f'\t\t\t\t<LINE s="{s}">{escape(t)}</LINE>' if s else f'\t\t\t\t<LINE>{escape(t)}</LINE>'
              for s, t in lines]
        x.append('\t\t\t</INFO>')
        if h:
            dl = {
                'ver': '1.00', 'type': 'CONTENT', 'title': title, 'title_id': tid,
                'title_sub_id': h['title_sub_id'], 'dldata_size': str(h['size']),
                'inst_size': str(it['inst_size']), 'content_type': 'PS2HDD',
                'pat_name': pat_name, 'pat_size': str(it['pat_size']),
                'inst_alloc_type': 'NORMAL', 'do_id': '',
                'application_name': it.get('application_name') or title,
                'jump_flag': it.get('jump_flag', 'boot'), 'id': f'dl{n}',
                'thumbnail_image': url(image or default_thumb), 'nextref': 'pkgmenu.xml', 'cref': url('pkg/' + pkg_name),
            }
            x.append('\t\t\t<DNAS_Download_nokey\n'
                     + '\n'.join(f'\t\t\t\t{k}={quoteattr(v)}' for k, v in dl.items()) + ' />')
        x.append('\t\t</ITEM>')
        report.append(f'{n}: {tid} {title} — {pat_name}, ' + (mb(h['size']) if h else 'заглушка (нет файла)')
                      + (', info.sys' if db else ''))

    x += ['\t</ITEM_LIST>', '</RESOURCE>', '']
    with open(os.path.join(out, 'pkgmenu.xml'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(x))

    subprocess.run(['sh', os.path.join(SERVER, 'tools', 'small', 'sc.sh'), os.path.join(HERE, 'pkgmenu.sma'),
                    os.path.join(out, 'pkgmenu.amx')], check=True)
    stale = os.path.join(out, 'pkgmenu.bnx')
    if os.path.exists(stale):
        os.remove(stale)
    print('\n'.join(report))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--catalog', default=os.path.join(HERE, 'catalog.json'))
    ap.add_argument('--out', default=os.path.join(SERVER, 'channels', 'pkgstore'))
    ap.add_argument('--base-url', default='')
    ap.add_argument('--public', action='store_true', help='сайт для публикации: только пакеты "public"')
    ap.add_argument('--infodb', default=os.path.join(SERVER, 'database', 'info_sys_database.csv'))
    a = ap.parse_args()
    with open(a.catalog, encoding='utf-8') as f:
        cat = json.load(f)
    build(cat, a.out, a.base_url, load_infodb(a.infodb), a.public)


if __name__ == '__main__':
    main()
