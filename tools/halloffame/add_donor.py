#!/usr/bin/env python3
"""Register or update a donor entry in Hall of Fame donors.json."""

import argparse
import datetime
import json
import re
import sys


def parse_since(raw):
    raw = (raw or '').strip()
    m = re.match(r'^(\d{4}-\d{2})', raw)
    if m:
        return m.group(1)
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m')


def resolve_tier(raw_tier, amount_str, promo_until, tiers):
    tier = (raw_tier or '').strip().lower()
    if not tier or tier == 'auto':
        today = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%d')
        if promo_until and today <= promo_until:
            tier = 'platinum'
        else:
            amt = None
            if (amount_str or '').strip():
                try:
                    amt = float(amount_str)
                except ValueError:
                    amt = None
            if amt is not None:
                if amt >= 50:
                    tier = 'platinum'
                elif amt >= 20:
                    tier = 'gold'
                elif amt >= 10:
                    tier = 'silver'
                else:
                    tier = 'supporter'
            else:
                tier = 'supporter'
        if tier not in tiers and tiers:
            tier = next(iter(tiers))
    if tier not in tiers:
        sys.exit(f'unknown tier: {tier}')
    return tier


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--donors', required=True)
    ap.add_argument('--nick', required=True)
    ap.add_argument('--msg', default='')
    ap.add_argument('--tier', default='auto')
    ap.add_argument('--since', default='')
    ap.add_argument('--amount', default='')
    ap.add_argument('--promo-until', default='2026-12-15')
    a = ap.parse_args()

    nick = a.nick.strip()
    if not nick:
        sys.exit('nick must not be empty')

    msg = ' '.join((a.msg or '').split()) or '-'
    since = parse_since(a.since)

    with open(a.donors, 'r', encoding='utf-8') as f:
        cfg = json.load(f)

    order = {t['id']: i for i, t in enumerate(cfg['tiers'])}
    tier = resolve_tier(a.tier, a.amount, a.promo_until.strip(), order)

    donors = cfg.setdefault('donors', [])
    existing = next((d for d in donors if d.get('nick', '').strip().lower() == nick.lower()), None)
    if existing is not None:
        cur_tier = existing.get('tier', '')
        if cur_tier not in order or order[tier] < order[cur_tier]:
            existing['tier'] = tier
        if msg != '-':
            existing['msg'] = msg
        if not existing.get('since'):
            existing['since'] = since
    else:
        donors.append({
            'nick': nick,
            'tier': tier,
            'since': since,
            'msg': msg,
        })

    with open(a.donors, 'w', encoding='utf-8') as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
        f.write('\n')


if __name__ == '__main__':
    main()
