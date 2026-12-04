# Pills

Version and kind pills (#1044) mark the changes a reader must not miss: what changed, and in
which release. Use them lightly: a release's headline sections and its changelog page, and
anything a user on an older release must know (Breaking, a behaviour change). Not every
section.

<span class="fwh-pill fwh-pill--breaking">Breaking</span>
<span class="fwh-pill fwh-pill--added">Added</span>
<span class="fwh-pill fwh-pill--changed">Changed</span>
<span class="fwh-pill fwh-pill--fixed">Fixed</span>
<span class="fwh-pill fwh-pill--removed">Removed</span>
<span class="fwh-pill fwh-pill--version">0.5.73</span>

## How to write one

On its own line, under the heading (a blank line before and after):

```html
<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.73</span>
```

- **Kinds:** `breaking` (red), `added` (green), `changed` (blue), `fixed` (amber), `removed`
  (grey). The text is the kind, in Sentence case.
- **Version:** `fwh-pill--version`, the release the change shipped in.
- **Not in the heading itself:** the pill's text would become part of the heading's anchor and
  of the page's table of contents, and links to the section would break.
- The styles are `docs/stylesheets/pills.css` (light and dark). No plugin: plain inline HTML,
  which `md_in_html` and `attr_list` already allow.

## When

In the release run (`docs/TEST_POLICY.md`, release section): after `tools/changelog_index.py
release`, add the pills to the headline sections and to the top of `docs/changelog/X.Y.Z.md`.
A pill stays when later releases ship; a section changed again gets the newer pill.
