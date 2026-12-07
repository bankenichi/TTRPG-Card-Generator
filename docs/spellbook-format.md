# Spellbook format for TTRPG Card Generator (additional library import)

The card generator will import a homebrew **spellbook** as an *additional library*, kept beside the main library and not replacing it. A spellbook is **one UTF-8 JSON file** (`.json`, under 20 MB). The import is **data only**: nothing in the file is ever run. HTML is not supported, and unsafe markup is stripped. Write plain text.

## File

```json
{
  "_meta": {
    "sources": [
      { "json": "HSB", "abbreviation": "HSB", "full": "My Homebrew Spellbook", "version": "1.0" }
    ]
  },
  "spell": [ { ...one spell... }, { ... } ]
}
```

- `_meta.sources`: at least one entry.
  - `json` is the source code that every spell's `source` field must use. Pick something short and unique, made of letters, digits and `-`. Do not reuse official codes such as PHB, XPHB, XGE or TCE.
  - `abbreviation` is what prints on the card.
  - `full` is shown as the hover title.
- `spell`: the array of spells. Any other top-level key is ignored.

## One spell

```json
{
  "name": "Ember Lance",
  "source": "HSB",
  "level": 3,
  "school": "V",
  "time": [ { "number": 1, "unit": "action" } ],
  "range": { "type": "line", "distance": { "type": "feet", "amount": 60 } },
  "components": { "v": true, "s": true, "m": "a charred splinter of oak" },
  "duration": [ { "type": "instant" } ],
  "meta": { "ritual": false },
  "classes": { "fromClassList": [ { "name": "Sorcerer" }, { "name": "Wizard" } ] },
  "entries": [
    "A lance of fire erupts from your hand. Each creature in a 60-foot-long, 5-foot-wide line makes a Dexterity saving throw, taking {@damage 6d6} Fire damage on a failed save or half as much damage on a successful one."
  ],
  "entriesHigherLevel": [
    {
      "type": "entries",
      "name": "Using a Higher-Level Spell Slot",
      "entries": [ "The damage increases by {@scaledamage 6d6|3-9|1d6} for each spell slot level above 3." ]
    }
  ]
}
```

| Field | Required | Values |
| --- | --- | --- |
| `name` | yes | Display name. Use a unique name per spell in the book. A name that matches an official spell is kept as its own card, labelled with your source. |
| `source` | yes | One of the `_meta.sources[].json` codes. |
| `level` | yes | Integer from 0 (cantrip) to 9. Prints in the card's corner badge. |
| `school` | yes | One letter: `A` Abjuration, `C` Conjuration, `D` Divination, `E` Enchantment, `I` Illusion, `N` Necromancy, `T` Transmutation, `V` Evocation. It sets the card's colours. |
| `time` | yes | `[{ "number": 1, "unit": U }]`, where U is `action`, `bonus`, `reaction`, `minute` or `hour`. A reaction adds `"condition": "which you take when ..."`. Only the first entry prints. |
| `range` | yes | `{ "type": T, "distance": { "type": D, "amount": N } }`. T is `point` (ordinary range), `line`, `cone`, `cube`, `sphere`, `emanation`, `cylinder`, `radius` or `special`. D is `feet`, `miles`, `self`, `touch`, `sight` or `unlimited`, and `amount` is needed for feet and miles. An area that starts at the caster uses its shape as T, D `feet` and the size as `amount`, as the official data does: Burning Hands is `{ "type": "cone", "distance": { "type": "feet", "amount": 15 } }`. |
| `components` | yes | `v` and `s` are booleans. `m` is a string, or `{ "text": "...", "cost": 10000, "consume": true }` (cost in copper pieces; only `text` prints). Leave out any component the spell does not have. |
| `duration` | yes | `[{ "type": "instant" }]`, or `[{ "type": "timed", "duration": { "type": U, "amount": N }, "concentration": true }]` with U one of `round`, `minute`, `hour` or `day` (singular; the card adds the plural). `"permanent"` prints as "Until dispelled", and add `"ends": ["dispel", "trigger"]` when it applies. `"special"` prints as "Special". Only the first entry prints. |
| `meta.ritual` | no | `true` prints "Ritual" in the footer. |
| `classes.fromClassList` | no | `[{ "name": "Wizard" }]`. Names print in the footer and drive the class filter. Use the class names exactly as printed. A `source` on each entry is allowed and ignored. |
| `entries` | yes | The spell text, as an array of blocks (see below). |
| `entriesHigherLevel` | no | The same blocks, printed after `entries`. The usual form is one `entries` block named "Using a Higher-Level Spell Slot" (2024 wording) or "At Higher Levels". |
| `page` | no | Integer page number. |

Other keys (`damageInflict`, `savingThrow`, `areaTags`, `miscTags` and so on) are accepted and ignored by the cards. Fill them in if your tool already knows them.

## Text blocks (in `entries` and `entriesHigherLevel`)

- **A string** is one paragraph.
- **A named sub-section:** `{ "type": "entries", "name": "Heading", "entries": [ ...blocks... ] }`.
- **A bulleted list:** `{ "type": "list", "items": [ "string", ... ] }`.
- **A list with run-in names:** `{ "type": "list", "items": [ { "type": "item", "name": "Fire", "entry": "text" } ] }`.
- **A table:** `{ "type": "table", "caption": "optional", "colLabels": ["d6", "Effect"], "rows": [["1", "text"], ["2", "text"]] }`.

## Inline markup (optional)

Text may carry `{@tag text}` markup, and every tag prints as plain text:

| Markup | Prints |
| --- | --- |
| `{@damage 2d6}` and `{@dice 1d4}` | The dice. |
| `{@scaledamage 8d6\|3-9\|1d6}` | The third part (1d6). |
| `{@dc 15}` | DC 15 |
| `{@condition Frightened}`, `{@spell Fire Bolt}`, `{@creature Wolf}`, `{@item Rope}` | The name. |
| `{@b text}` and `{@i text}` | The text, unstyled. |
| Any other tag | Its first part. |

Writing the dice and names as plain text works just as well.

## Several books

Each spellbook is one file and one source. Users can import several, and each is listed and removed on its own.
