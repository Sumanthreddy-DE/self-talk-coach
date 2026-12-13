# Anki export (VPS → laptop)

<!-- pinned 40 -->

Make an Anki deck from your approved practice items on the VPS, then open it on the laptop.
The `.apkg` file is a deck package, not a page: Anki has to import it once to show the cards.
On a laptop with Anki desktop installed, double-clicking the file does that import.

## One time: move the database from the laptop to the VPS

On the laptop, the database is `data\db\self_talk_coach.sqlite` inside your self-talk-coach
folder. Copy it into the `inbox` network drive (the writable Samba share). Then, on the VPS:

```bash
mkdir -p ~/projects/self-talk-coach/data/db
mv ~/inbox/self_talk_coach.sqlite ~/projects/self-talk-coach/data/db/
```

From then on the VPS copy is the real one. Stop recording into the laptop copy, or the two
drift apart.

## Each time: export the deck

```bash
cd ~/projects/self-talk-coach
.venv/bin/stc export anki
```

It prints `Exported practice items: N` and the file path. Add `--all` to re-export items that
went out before.

## Open it on the laptop

On the `projects` network drive, open `self-talk-coach\data\exports\anki\` and double-click the
newest `stc-<time>.apkg`. Anki imports it into the deck `self-talk-coach`. Check: card count,
formatting, umlauts.
