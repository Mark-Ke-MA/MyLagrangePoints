# MQElite 0.2.0 RC8

RC8 removes a hot-tree fragility discovered during legacy normalization.
Dot-prefixed filesystem and editor metadata is now ignored consistently by
bootstrap inspection, canonical source loading, index rebuild, and monthly
archive planning. Ignored entries are never read as memory, indexed, copied
into an archive, or treated as canonical evidence.

The rule deliberately covers the general class of hidden metadata instead of
special-casing Finder: `.DS_Store`, AppleDouble `._*`, `.vscode`, `.obsidian`,
and other dot-prefixed entries are harmless at the hot root or inside a month
directory. Canonical MQElite month and L2 names cannot begin with a dot.

Non-hidden unknown entries still fail closed, and non-hidden month directories
must have an exact, valid `YYYY-MM` name. RC8 changes discovery only; it does
not alter L2 bytes, active archive pointers, existing generations, retention,
the scheduler, or any persona data.
