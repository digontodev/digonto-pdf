"""Translate the Digonto app texts (strings-en.json) with Argos Translate (open source, runs here, offline after download)."""
import json, sys, re
import argostranslate.package as pkg, argostranslate.translate as tr
LANGS = sys.argv[1].split(",")
src = json.load(open(".github/i18n/strings-en.json"))
pkg.update_package_index()
avail = pkg.get_available_packages()
for lang in LANGS:
    p = next((x for x in avail if x.from_code == "en" and x.to_code == lang), None)
    if not p:
        print(lang, "no model"); continue
    pkg.install_from_path(p.download())
    out = {}
    for s in src:
        # keep a trailing "…" / ":" and leading/trailing spaces as they are
        m = re.match(r"^(\s*)(.*?)([.…:]*)(\s*)$", s, re.S)
        core = m.group(2)
        t = tr.translate(core, "en", lang) if core else core
        out[s] = m.group(1) + t + m.group(3) + m.group(4)
    json.dump(out, open(f"out/strings-{lang}.json", "w"), ensure_ascii=False, indent=0, sort_keys=True)
    print(lang, len(out))
