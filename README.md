# ReNavi support & Hall of Fame

The support page of [ReNavi](https://github.com/ReNavi-ps2/renavi) and the Hall of Fame donor list.

- **Support page:** [renavi-ps2.github.io/support](https://renavi-ps2.github.io/support/), the target of the QR code in **System Configuration → About** and in the Hall of Fame channel.
- **Hall of Fame:** [HALL_OF_FAME.md](HALL_OF_FAME.md).

## How the console gets the list
The Hall of Fame channel works offline: ReNavi ships a copy of the list. When the console is online, the background script `rc.hofsync` checks `halloffame/hof_data.ver` (the `hof=` key in `/opt0/bn/sysconf/servers.conf`) and, when it changes, downloads `halloffame/hof_data.tar.gz` with the channel pages and name images. ReNavi updates also bring the latest list.

## Updating the list
Edit `halloffame/donors.json` and push. The [Hall of Fame workflow](.github/workflows/hall-of-fame.yml) rebuilds the pages, the name images, `hof_data.*` and `HALL_OF_FAME.md`.

```json
{ "nick": "Name", "tier": "gold", "since": "2026-12", "msg": "-", "consent": true }
```

Only supporters who agreed to be listed are added; entries with `"consent": false` are skipped. The file holds tiers, not amounts.

To build locally (ImageMagick needed): `python3 tools/halloffame/build_hof.py --donors halloffame/donors.json --out halloffame --no-compile --markdown HALL_OF_FAME.md.part`.

## License
The tools are licensed under [GPL-3.0](LICENSE).
