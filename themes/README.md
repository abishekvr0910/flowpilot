# Themes

A theme changes what your spoken words look like while they are already on their
way into your editor. Dictation itself is unchanged: the words reach your app
first, the overlay replays them afterwards. The overlay never takes keyboard
focus and never inserts text.

**We ship no franchise characters.** Verdigris, Verdant Arcana, and Corner Cat are original.
Your desktop is yours — put whatever you like in your local themes folder. The
bundled packs, the release archive, and the docs stay original so the project
stays publishable. Please don't open a pull request containing someone else's
character.

## Where themes live

| Root | Path | Purpose |
|---|---|---|
| Bundled | `<repo>/themes` (or `<install>/themes`) | Ships with the app. Read-only by convention. |
| Installed | `~/.flowpilot/themes` | Yours. Drop folders here. Overridable with `FLOWPILOT_THEMES_DIR`. |

If both roots contain the same `id`, **the installed copy wins**, so you can fix
a starter without editing the app. Folders beginning with `_` or `.` are ignored
(`_template` is documentation).

## Turn the overlay on

The overlay is off by default. In the tray menu open **✨ Word Theme** and choose
**↻ Reload Themes** after adding a pack, then pick the theme. A theme with no
`character` block shows words only.

## The whole format

A pack is one folder with one `theme.json`. Nothing is executed, nothing is
fetched, no file outside the folder is read.

```json
{
  "schema_version": 1,
  "id": "mint-ink",
  "name": "Mint Ink",
  "words": {
    "effect": "glow",
    "color": "#B9FFD9",
    "accent": "#36CE84",
    "glow_alpha": 90
  },
  "reveal": { "word_ms": 55, "hold_ms": 2200 },
  "character": { "renderer": "verdigris" }
}
```

| Field | Required | Rules |
|---|---|---|
| `schema_version` | yes | must be `1` |
| `id` | yes | lowercase letters, digits, hyphens, 2–41 chars |
| `name` | yes | 1–60 characters, shown in the picker |
| `words.effect` | no | `glow`, `arcane_pulse`, or `plain` (default `glow`) |
| `words.color` | no | `#RRGGBB`, the letters themselves (default `#F5F7FA`) |
| `words.accent` | no | `#RRGGBB`, the glow/panel colour (default `#36CE84`) |
| `words.glow_alpha` | no | `0`–`255`, glow strength (default `90`) |
| `reveal.word_ms` | no | `10`–`400` ms of pace per word (default `55`) |
| `reveal.hold_ms` | no | `0`–`15000` ms the words stay after the reveal (default `2200`) |
| `character.renderer` | no | `verdigris`, `corner-cat`, or omit for words only |

The reveal is bounded: a whole utterance always finishes between 220 ms and
1200 ms, so a long paragraph never becomes a slideshow. `word_ms` sets the pace;
the bounds keep it readable.

### Characters

- `verdigris` — the hooded Verdant Arcana warden. Appears beside the words only;
  its eyes and chest sigil brighten as they land.
- `corner-cat` — a small ginger cat that **perches beside the companion** the
  whole time the theme is on. It sleeps while the room is quiet, wakes when the
  microphone hears speech, and hops **once** when a spoken utterance is
  delivered. It does not hop on silence, on a cancelled or blocked dictation, or
  on a recovery paste. It hides when the companion is hidden. With reduced
  motion on, it still wakes and sleeps but does not hop or sway.

### Effects

- `plain` — the words only. Cheapest, best for slow machines.
- `glow` — a soft halo in the accent colour.
- `arcane_pulse` — the glow plus a ring that expands out of each new word.

## Make your own in five minutes

1. Copy `themes/_template` into `~/.flowpilot/themes/` and rename the folder.
2. Open `theme.json`, change `id` (must match nothing else) and `name`.
3. Change `words.color` and `words.accent` to any `#RRGGBB`.
4. Tray menu → **✨ Word Theme** → **↻ Reload Themes** → pick your theme.
5. Dictate one sentence in an empty Notepad window.

No restart, no build step, no registry edit.

## When a pack is broken

A malformed pack never breaks dictation and never blanks the overlay. The
loader keeps the theme that was already working and reports what was wrong:

- invalid JSON → `invalid JSON at line N: ...`
- wrong colour → `words.color must be a #RRGGBB colour, got 'green'`
- duplicate id → `duplicate id 'mint-ink' (keeping mint-ink)`
- missing file → `missing theme.json`

Fix the file and reload. There is no state to clear.

## Limits

- `theme.json` up to 64 KiB, up to 64 packs scanned.
- Data only. A pack is JSON, and later PNG sprite sheets. There is no scripting
  hook, and none is planned — that is what keeps "install a stranger's theme"
  defensible.
- Characters are built into the app in this release. Sprite packs are a later
  step; see `docs/scope/FLOWPILOT_CHARACTER_PLATFORM_STRATEGY.md`.
