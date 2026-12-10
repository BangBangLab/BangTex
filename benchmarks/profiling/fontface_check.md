# Linux face cleanup regression

Run `python3 benchmarks/profiling/fontface_check.py --engine build/bangtex`
with the same `TEXMFCNF` as for the other native engine checks. The script
requires GNU/Linux, fontTools, strace and Fontconfig. It creates its own
temporary outline font, Fontconfig directory and cache; it needs no TeX format.

The font's PostScript name (ID 6) is represented by a Unicode-platform record.
Bundled FreeType 2.5.5 can open the face but does not obtain a PostScript name
from this record. The engine therefore rejects it as before. The test verifies
the actual null-font result, and uses the file-backed mmap to check that the
temporarily opened face releases the mapping before process exit. This is a
resource-lifetime check for the Linux mmap build, not a throughput benchmark.

On this host the original `:outline=true` catalog had 3,670 unique
`(FC_FILE, FC_INDEX)` pairs. The bundled FreeType opened 3,550; none
of those returned a null PostScript name. No ordinary-corpus speedup is
claimed. Bitmap fonts were not counted: the default engine filter excludes
them.
