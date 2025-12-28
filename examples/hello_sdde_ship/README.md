# Hello SDDE Ship

This example is the smallest end-to-end project that:

1. expresses intent in SDDL,
2. compiles to JSON,
3. passes semantic lint, and
4. ships as a deterministic kernel ship bundle.

Run:

```bash
mkdir -p dist
python3 tools/sddl_compile.py examples/hello_sdde_ship/project.sddl --strict --emit-primitives
python3 tools/sddl_lint.py examples/hello_sdde_ship/project.sddl --strict --emit-primitives --json-out dist/hello_sdde_ship_lint.json --fail-on-warn
python3 tools/ship_bundle.py --root examples/hello_sdde_ship --out dist/hello_sdde_ship_bundle.zip
```
