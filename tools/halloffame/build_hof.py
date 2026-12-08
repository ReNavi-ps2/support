#!/usr/bin/env python3
"""
build_hof.py — канал «Hall of Fame» (аллея донатеров) из списка донатеров.

  python3 tools/halloffame/build_hof.py [--donors FILE] [--out DIR] [--no-compile] [--markdown FILE]

Читает donors.json (нет — donors.sample.json с заглушками), пишет в DIR (по умолчанию channels/halloffame):
  hof.xml, hof_2.xml …   страницы по page_size донатеров + пункт «Support» в конце каждой
  img/names_N_K.png      атласы подписей страницы N по 8 строк 256×32 (белый текст на прозрачном)
  hof.amx                скрипт tools/halloffame/hof.sma (Small 2.1.0 из open-bn, tools/small/sc.sh)
--markdown — ещё и список для README профиля на GitHub (тот же порядок и уровни).

Донатер с "consent": false не попадает никуда. Сумм в файле нет — только уровень (tier).
Порядок в XML: по уровням (как в tiers), внутри уровня — по дате (since), затем по нику. Скрипт при
каждом заходе слегка перемешивает пункты внутри уровня (shuffle, по умолчанию 3; 0 — без случая):
ранние донатеры чаще впереди, но не всегда (hof.sma shuffle()).
Подписи рисует ImageMagick (magick) шрифтом Arial Unicode: кириллица, CJK, диакритика
не зависят от шрифтов bn. Панель внизу пишет шрифт bn (ширина строк — em() из PKG Catalog).
"""

import argparse
import gzip
import hashlib
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import tarfile
import zlib
from xml.sax.saxutils import escape, quoteattr

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(SERVER, 'tools', 'pkgstore'))
from build_pkgstore import em, wrap  # noqa: E402

# Шрифт подписей: HOF_FONT или первый найденный (macOS — Arial Unicode, Linux/CI — Noto Sans CJK)
FONTS = ['/System/Library/Fonts/Supplemental/Arial Unicode.ttf',
         '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
         '/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc']
FONT = os.environ.get('HOF_FONT') or next((f for f in FONTS if os.path.exists(f)), FONTS[0])
MAGICK = ['magick'] if shutil.which('magick') else ['convert']   # ImageMagick 7 / 6 (Ubuntu)
CELL_W, CELL_H = 256, 32
ATLAS_ROWS = 8                  # атлас 256×256: сцена bn не рисует текстуры больше (§173)
MAX_ROWS = 32                   # до 4 атласов на страницу
PANEL_EM = 37.0                 # строка панели: ~520 px при 14 px
STEP_Z = 560.0                  # шаг аллеи вглубь
SIDE_X = 190.0
MONTHS = 'January February March April May June July August September October November December'.split()


def write_ring_png(dst, size=256):
    """Generates a 256x256 RGBA glowing ring texture (PSML 1.1 Scene max texture size)."""
    half = size / 2.0
    rows = []
    for y in range(size):
        dy = y + 0.5 - half
        row = bytearray([0])
        for x in range(size):
            dx = x + 0.5 - half
            r = math.hypot(dx, dy) / half
            # Main sharp ring at r=0.76 + soft halo + subtle inner ring at r=0.48
            a = (math.exp(-((r - 0.76) / 0.045) ** 2)
                 + 0.45 * math.exp(-((r - 0.76) / 0.14) ** 2)
                 + 0.35 * math.exp(-((r - 0.48) / 0.05) ** 2))
            if r > 0.96:
                a *= max(0.0, (1.0 - r) / 0.04)
            alpha = min(255, max(0, int(round(a * 255.0))))
            row.extend((255, 255, 255, alpha))
        rows.append(bytes(row))

    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)

    raw = b''.join(rows)
    ihdr = struct.pack('>IIBBBBB', size, size, 8, 6, 0, 0, 0)
    png = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', ihdr) + chunk(b'IDAT', zlib.compress(raw, 9)) + chunk(b'IEND', b'')
    with open(dst, 'wb') as f:
        f.write(png)


def since_text(s):
    try:
        y, m = s.split('-')[:2]
        return f'since {MONTHS[int(m) - 1]} {y}'
    except (ValueError, IndexError):
        return f'since {s}' if s else ''


def im_text(t):
    """Текст для label: без подстановок ImageMagick (%, \\, @ в начале — чтение файла)."""
    t = t.replace('\\', '\\\\').replace('%', '%%')
    return ' ' + t if t.startswith('@') else t


def atlas(names, rows, dst):
    """Одна строка атласа на подпись: текст ужимается до 248×30 и центрируется в ячейке 256×32."""
    cmd = list(MAGICK)
    for i in range(rows):
        if i < len(names):
            cmd += ['(', '-background', 'none', '-fill', 'white', '-font', FONT, '-pointsize', '40',
                    'label:' + im_text(names[i]), '-resize', f'{CELL_W - 8}x{CELL_H - 2}>',
                    '-gravity', 'center', '-extent', f'{CELL_W}x{CELL_H}', '+gravity', '+repage', ')']
        else:
            cmd += ['(', '-size', f'{CELL_W}x{CELL_H}', 'xc:none', ')']
    cmd += ['-append', '+repage', 'PNG32:' + dst]
    subprocess.run(cmd, check=True)


def info_lines(d, tier):
    lines = [(1, d['nick'])]
    lines.append((2, ' · '.join(filter(None, [tier['name'], since_text(d.get('since', ''))]))))
    msg = d.get('msg', '').strip()
    if msg:
        w = wrap(msg, PANEL_EM)
        if len(w) > 2:
            w = w[:2]
            w[1] = w[1].rstrip() + '…'
        lines += [(0, t) for t in w]
    return lines


def item_xml(i, x, y, z, size, color, plate, kind, lines, tier=99):
    a = dict(id=str(i), tier=str(tier), x=f'{x:.1f}', y=f'{y:.1f}', z=f'{z:.1f}', size=f'{size:.2f}',
             r=f'{color[0]:.2f}', g=f'{color[1]:.2f}', b=f'{color[2]:.2f}', plate=str(plate), kind=kind)
    x_ = ['\t\t<ITEM ' + ' '.join(f'{k}={quoteattr(v)}' for k, v in a.items()) + '>', '\t\t\t<INFO>']
    x_ += [f'\t\t\t\t<LINE s="{s}">{escape(t)}</LINE>' for s, t in lines]
    x_ += ['\t\t\t</INFO>', '\t\t</ITEM>']
    return x_


def page_name(n):
    return 'hof.xml' if n == 1 else f'hof_{n}.xml'


def build(cfg, out):
    tiers = {t['id']: t for t in cfg['tiers']}
    order = {t['id']: k for k, t in enumerate(cfg['tiers'])}
    donors = [d for d in cfg['donors'] if d.get('consent', True) is not False]
    bad = [d['nick'] for d in donors if d.get('tier') not in tiers]
    if bad:
        sys.exit(f'неизвестный уровень у: {", ".join(bad)}')
    donors.sort(key=lambda d: (order[d['tier']], d.get('since', ''), d['nick'].lower()))
    size = max(1, min(int(cfg.get('page_size', 24)), MAX_ROWS - 1))
    pages = [donors[k:k + size] for k in range(0, len(donors), size)] or [[]]
    sup = cfg['support']

    img_dir = os.path.join(out, 'img')
    os.makedirs(img_dir, exist_ok=True)
    for f in os.listdir(img_dir):
        if f.endswith('.png') and (f.startswith('names_') or f == 'ring.png'):
            os.remove(os.path.join(img_dir, f))
    for f in os.listdir(out):
        if f.startswith('hof') and f.endswith('.xml'):
            os.remove(os.path.join(out, f))

    qr_url = sup.get('qr_url', 'https://renavi-ps2.github.io/support')
    qr_rel = 'img/qr_support.png'
    qr_dst = os.path.join(out, qr_rel)
    qr_cached = os.path.join(SERVER, 'tools', 'tm2', 'qr_support.png')
    make_qr = os.path.join(SERVER, 'tools', 'make_qr.py')
    if qr_url == 'https://renavi-ps2.github.io/support' and os.path.exists(qr_cached):
        shutil.copy2(qr_cached, qr_dst)
    elif os.path.exists(make_qr):
        subprocess.run(['python3', make_qr, qr_url, qr_dst, '--size', '128'], check=True)
    elif not os.path.exists(qr_dst):
        sys.exit(f'missing {qr_dst} and {make_qr}')

    ring_rel = 'img/ring.png'
    write_ring_png(os.path.join(out, ring_rel))

    for n, page in enumerate(pages, 1):
        names = [d['nick'] for d in page] + [sup['plate']]
        atl = []
        for k in range(0, len(names), ATLAS_ROWS):
            part = names[k:k + ATLAS_ROWS]
            rows = 1 << math.ceil(math.log2(len(part))) if len(part) > 1 else 1
            img = f'img/names_{n}_{k // ATLAS_ROWS + 1}.png'
            atlas(part, rows, os.path.join(out, img))
            atl.append(f'\t<ATLAS rows="{rows}">{img}</ATLAS>')

        x = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<RESOURCE version="1.1" xmlns="http://www.scei.co.jp/bn/2002/">',
             '\t<SCRIPT id="main" src="hof.amx" type="binary/small" />',
             f'\t<TEXT id="title">{escape(cfg.get("title", "Hall of Fame"))}</TEXT>',
             f'\t<TEXT id="empty">{escape(cfg.get("empty", ""))}</TEXT>',
             f'\t<TEXT id="page">{f"Page {n} / {len(pages)}" if len(pages) > 1 else ""}</TEXT>',
             f'\t<QR>{qr_rel}</QR>',
             f'\t<RING>{ring_rel}</RING>'] + atl
        if n > 1:
            x.append(f'\t<LINK id="prev">{page_name(n - 1)}</LINK>')
        if n < len(pages):
            x.append(f'\t<LINK id="next">{page_name(n + 1)}</LINK>')
        x.append(f'\t<ITEM_LIST shuffle="{int(cfg.get("shuffle", 3))}">')
        for i, d in enumerate(page):
            t = tiers[d['tier']]
            side = -1.0 if i % 2 == 0 else 1.0
            x += item_xml(i, side * SIDE_X, 40.0 * math.sin(i * 1.3), -STEP_Z * i, t.get('size', 1.0),
                          t['color'], i, 'donor', info_lines(d, t), order[d['tier']])
        i = len(page)
        lines = [(1, sup['title'])] + [(0, s) for s in sup.get('lines', [])][:2]
        links = sup.get('links', [])
        if links:
            lines.append((3, '   '.join(links)))
        x += item_xml(i, 0.0, 0.0, -STEP_Z * i - 200.0, 1.8, [1.0, 0.45, 0.6], i, 'support', lines)
        x += ['\t</ITEM_LIST>', '</RESOURCE>', '']
        with open(os.path.join(out, page_name(n)), 'w', encoding='utf-8') as f:
            f.write('\n'.join(x))
        for s, t in (l for d in page for l in info_lines(d, tiers[d['tier']])):
            if s == 1 and em(t) * 22 > 520:
                print(f'внимание: ник «{t}» в панели шире строки', file=sys.stderr)
    write_data_bundle(out)
    print(f'{len(donors)} донатеров, страниц: {len(pages)} → {out}')
    return donors


def write_data_bundle(out):
    """Упаковывает динамическую часть (hof*.xml + img/names_*.png) в hof_data.tar.gz и пишет хеш в hof_data.ver."""
    rel_files = sorted(f for f in os.listdir(out) if f.startswith('hof') and f.endswith('.xml'))
    img_dir = os.path.join(out, 'img')
    if os.path.isdir(img_dir):
        rel_files += sorted('img/' + f for f in os.listdir(img_dir)
                            if f.endswith('.png') and (f.startswith('names_') or f == 'ring.png'))
    tar_path = os.path.join(out, 'hof_data.tar.gz')
    with open(tar_path, 'wb') as raw:
        with gzip.GzipFile(filename='', mode='wb', fileobj=raw, mtime=0) as gz:
            with tarfile.open(fileobj=gz, mode='w') as tf:
                for rel in rel_files:
                    full = os.path.join(out, rel)
                    ti = tf.gettarinfo(full, arcname=rel)
                    ti.uid = ti.gid = 0
                    ti.uname = ti.gname = 'root'
                    ti.mtime = 0
                    with open(full, 'rb') as fp:
                        tf.addfile(ti, fp)
    with open(tar_path, 'rb') as fp:
        ver = hashlib.sha256(fp.read()).hexdigest()[:16]
    with open(os.path.join(out, 'hof_data.ver'), 'w', encoding='utf-8') as fp:
        fp.write(ver + '\n')


def markdown(cfg, donors, dst):
    """Список для README профиля организации: по уровням, через запятую."""
    tiers = cfg['tiers']
    out = ['<!-- generated by tools/halloffame/build_hof.py -->']
    for t in tiers:
        names = [d['nick'] for d in donors if d['tier'] == t['id']]
        if names:
            out.append(f'**{t["name"]}:** ' + ', '.join(names) + '  ')
    with open(dst, 'w', encoding='utf-8') as f:
        f.write('\n'.join(out) + '\n')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    real = os.path.join(HERE, 'donors.json')
    ap.add_argument('--donors', default=real if os.path.exists(real) else os.path.join(HERE, 'donors.sample.json'))
    ap.add_argument('--out', default=os.path.join(SERVER, 'channels', 'halloffame'))
    ap.add_argument('--no-compile', action='store_true')
    ap.add_argument('--markdown')
    a = ap.parse_args()
    with open(a.donors, encoding='utf-8') as f:
        cfg = json.load(f)
    os.makedirs(a.out, exist_ok=True)
    donors = build(cfg, a.out)
    if a.markdown:
        markdown(cfg, donors, a.markdown)
    if not a.no_compile:
        subprocess.run(['sh', os.path.join(SERVER, 'tools', 'small', 'sc.sh'), os.path.join(HERE, 'hof.sma'),
                        os.path.join(a.out, 'hof.amx')], check=True)
        stale = os.path.join(a.out, 'hof.bnx')
        if os.path.exists(stale):
            os.remove(stale)


if __name__ == '__main__':
    main()
