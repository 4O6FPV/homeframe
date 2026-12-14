#!/usr/bin/env python3
"""Third-party licences: collect them, check them against the policy, and write
THIRD_PARTY_NOTICES.md.

    scripts/third-party-notices.py npm    [--node-modules frontend/node_modules] -o npm.json
    scripts/third-party-notices.py pip    [--python /venv/bin/python] -o pip.json
    scripts/third-party-notices.py gradle --deps app=app-deps.txt --deps tablet=tablet-deps.txt
                                          --cache ~/.gradle/caches/modules-2/files-2.1 -o android.json
    scripts/third-party-notices.py report [--in npm.json --in pip.json --in android.json]
                                          [--out THIRD_PARTY_NOTICES.md] [--check] [--android SNAPSHOT]
    scripts/third-party-notices.py apps   [--check] [--android SNAPSHOT] [--out-dir DIR]

`apps` writes each Android app's own slice of the notices (APP_NOTICES) as a JSON
asset inside the APK, which its "Open-source licences" screen shows: the TV and
tablet apps carry their notices in every copy (docs/LICENSING.md, M3). It reads
the same inventory and the committed Android snapshot; `--check` fails when a
committed asset is out of date. `--out-dir` writes the assets under DIR (same
relative paths) instead of over the committed ones.

`--android SNAPSHOT` (report, apps): read the Android libraries from SNAPSHOT
instead of the committed licensing/android-deps.json, so a freshly collected
list can be turned into the files it implies without touching the tree
(scripts/ci.sh's android-notices step).

What is collected:

- **npm**: every package in frontend/package-lock.json, its licence read from
  its installed package.json. A package is *shipped* when the admin or the
  screen runtime imports it (a bare import in frontend/src, admin or runtime,
  outside tests), or a shipped package depends on it; everything else is a
  build or test tool, which is listed but never reaches a user.
- **pip**: every package in backend/requirements.lock, from the metadata of an
  environment that has the lock installed (`--python`). All of them ship in the
  server image. The screen agent has no dependencies outside the standard
  library.
- **gradle**: the TV and tablet apps' release runtime classpaths (the output of
  `gradle :<module>:dependencies --configuration directReleaseRuntimeClasspath`),
  each artifact's licence read from its POM in the Gradle cache (following
  parent POMs). Without a fresh `--in` for it, `report` uses the committed
  snapshot licensing/android-deps.json and says so.
- **inventory**: everything that is not a package (fonts, sounds, models,
  icons, vendored code, the bits of operating systems in our images):
  licensing/inventory.toml, written by hand. `report` checks that every font,
  sound, image and model file in the tree is covered by an entry there, so a
  new asset cannot arrive without its licence.

The policy (`--check`): anything shipped must be under a licence in ALLOWED,
or be listed with a reason in licensing/allowlist.toml. Copyleft (GPL, AGPL,
LGPL, SSPL, EUPL, CC-BY-SA), non-commercial (CC-BY-NC) and unknown licences
fail. Build-only tools are listed but not checked, since nothing of theirs is
distributed.

The project's own licence is read from LICENSE (its first line), so changing
the licence is a change to LICENSE only (docs/LICENSING.md).
Standard library only; Python 3.11+ (tomllib).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tomllib
import xml.etree.ElementTree as ET
from fnmatch import fnmatch
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LICENSING = ROOT / "licensing"

# --- licences ---------------------------------------------------------------

#: Permissive or attribution-only: fine to ship inside an MIT or Apache-2.0
#: project. OFL fonts and CC-BY media need their notice shipped too, which the
#: notices file does (its appendix carries the texts).
ALLOWED = {
    "MIT", "MIT-0", "ISC", "0BSD", "BSD-2-Clause", "BSD-3-Clause", "Apache-2.0",
    "Python-2.0", "PSF-2.0", "Unlicense", "CC0-1.0", "Zlib", "BlueOak-1.0.0",
    "OFL-1.1", "CC-BY-4.0", "MPL-2.0", "BSD-3-Clause-Clear", "X11",
    "MIT-CMU", "HPND", "LicenseRef-Project",
}

#: What a licence string, a Python classifier or a POM's licence name means.
ALIASES = {
    "mit license": "MIT", "the mit license": "MIT", "mit": "MIT", "expat": "MIT",
    "isc license": "ISC", "isc license (iscl)": "ISC", "isc": "ISC",
    "bsd": "BSD-3-Clause", "bsd license": "BSD-3-Clause", "new bsd license": "BSD-3-Clause",
    "bsd-3-clause": "BSD-3-Clause", "bsd 3-clause": "BSD-3-Clause",
    "the bsd license": "BSD-3-Clause", "3-clause bsd license": "BSD-3-Clause",
    "bsd 3-clause license": "BSD-3-Clause", "bsd-2-clause": "BSD-2-Clause",
    "bsd 2-clause license": "BSD-2-Clause", "simplified bsd": "BSD-2-Clause",
    "apache 2.0": "Apache-2.0", "apache-2.0": "Apache-2.0", "apache license 2.0": "Apache-2.0",
    "apache software license": "Apache-2.0", "apache license, version 2.0": "Apache-2.0",
    "the apache software license, version 2.0": "Apache-2.0",
    "the apache license, version 2.0": "Apache-2.0", "apache 2": "Apache-2.0",
    "apache license version 2.0": "Apache-2.0", "apache-2": "Apache-2.0",
    "python software foundation license": "PSF-2.0", "psf": "PSF-2.0", "psf-2.0": "PSF-2.0",
    "mozilla public license 2.0 (mpl 2.0)": "MPL-2.0", "mpl-2.0": "MPL-2.0", "mpl 2.0": "MPL-2.0",
    "the unlicense (unlicense)": "Unlicense", "public domain": "LicenseRef-Public-Domain",
    "gnu general public license, version 2 (gpl2), with the classpath exception": "GPL-2.0-with-classpath-exception",
    "eclipse public license - v 2.0": "EPL-2.0", "eclipse public license 2.0": "EPL-2.0",
}

#: PEP 639 / trove classifiers → SPDX.
CLASSIFIERS = {
    "MIT License": "MIT", "BSD License": "BSD-3-Clause", "ISC License (ISCL)": "ISC",
    "Apache Software License": "Apache-2.0", "Python Software Foundation License": "PSF-2.0",
    "Mozilla Public License 2.0 (MPL 2.0)": "MPL-2.0", "The Unlicense (Unlicense)": "Unlicense",
    "GNU General Public License v2 (GPLv2)": "GPL-2.0", "GNU General Public License v3 (GPLv3)": "GPL-3.0",
    "GNU Lesser General Public License v3 (LGPLv3)": "LGPL-3.0",
    "GNU Lesser General Public License v2 or later (LGPLv2+)": "LGPL-2.0-or-later",
}

DENIED_PATTERNS = ("GPL", "SSPL", "EUPL", "CC-BY-SA", "CC-BY-NC", "BUSL", "Commons-Clause",
                   "LicenseRef-Unknown", "LicenseRef-Proprietary")


def project_licence() -> str:
    """The project's SPDX id, from LICENSE's first line (the one place it lives)."""
    first = (ROOT / "LICENSE").read_text(encoding="utf-8").strip().splitlines()[0].strip()
    if first.startswith("MIT"):
        return "MIT"
    if first.startswith("Apache License") or first == "Apache License":
        return "Apache-2.0"
    return f"LicenseRef-{first.replace(' ', '-')}"


def normalise(raw: str | None) -> str:
    """One SPDX-ish expression for whatever a package declared."""
    if not raw:
        return "LicenseRef-Unknown"
    text = str(raw).strip()
    if text.startswith("(") and text.endswith(")"):
        text = text[1:-1].strip()
    if len(text) > 120 or "\n" in text:  # the whole licence text pasted in
        head = text.lower()
        for needle, spdx in (("mit license", "MIT"), ("permission is hereby granted, free of charge", "MIT"),
                             ("apache license", "Apache-2.0"), ("redistribution and use in source", "BSD-3-Clause")):
            if needle in head:
                return spdx
        return "LicenseRef-Unknown"
    if text.lower() in ALIASES:
        return ALIASES[text.lower()]
    # Already an SPDX expression ("MIT OR Apache-2.0", "Apache-2.0 AND BSD-3-Clause").
    parts = re.split(r"\s+(OR|AND|or|and)\s+", text)
    out = []
    for p in parts:
        if p.upper() in ("OR", "AND"):
            out.append(p.upper())
        else:
            p = p.strip("() ")
            out.append(ALIASES.get(p.lower(), p))
    return " ".join(out)


def allowed(expr: str) -> bool:
    """An OR expression passes when one side does; AND needs every side."""
    expr = expr.replace("(", " ").replace(")", " ")
    return any(all(t.strip() in ALLOWED for t in alt.split(" AND ")) for alt in expr.split(" OR "))


def denied_reason(expr: str) -> str:
    for pat in DENIED_PATTERNS:
        if pat in expr:
            return {"LicenseRef-Unknown": "unknown licence"}.get(pat, f"{pat} licence")
    return "not on the allowed list"


# --- npm --------------------------------------------------------------------

IMPORT_RE = re.compile(r"""(?:\bfrom\s+|\bimport\s*\(?\s*|\brequire\s*\(\s*)['"]([^'"./][^'"]*)['"]""")


def npm_shipped_roots(frontend: Path, declared: set[str]) -> set[str]:
    roots: set[str] = set()
    for sub in ("src", "admin", "runtime"):
        for f in (frontend / sub).rglob("*"):
            if f.suffix not in (".js", ".jsx", ".ts", ".tsx", ".mjs", ".css") or re.search(r"\.(test|testutil|spec)\.", f.name):
                continue
            if "harness" in f.parts or "node_modules" in f.parts:
                continue
            for spec in IMPORT_RE.findall(f.read_text(encoding="utf-8", errors="replace")):
                name = "/".join(spec.split("/")[:2]) if spec.startswith("@") else spec.split("/")[0]
                if name in declared:
                    roots.add(name)
    # Tailwind's generated CSS (its preflight) ends up in the admin's stylesheet.
    if "tailwindcss" in declared:
        roots.add("tailwindcss")
    return roots


def collect_npm(node_modules: Path) -> list[dict]:
    frontend = ROOT / "frontend"
    lock = json.loads((frontend / "package-lock.json").read_text())
    pkgs = lock["packages"]
    top = pkgs[""]
    declared = set(top.get("dependencies", {})) | set(top.get("devDependencies", {}))

    def resolve(name: str, from_path: str) -> str | None:
        # Node's lookup: the nearest node_modules up the tree.
        base = from_path
        while True:
            cand = f"{base}/node_modules/{name}" if base else f"node_modules/{name}"
            if cand in pkgs:
                return cand
            if not base:
                return None
            idx = base.rfind("/node_modules/")
            base = base[:idx] if idx >= 0 else ""

    shipped: set[str] = set()
    stack = [p for p in (resolve(r, "") for r in npm_shipped_roots(frontend, declared)) if p]
    while stack:
        path = stack.pop()
        if path in shipped:
            continue
        shipped.add(path)
        meta = pkgs[path]
        for dep in list(meta.get("dependencies", {})) + list(meta.get("optionalDependencies", {})):
            r = resolve(dep, path)
            if r:
                stack.append(r)
    out = []
    for path, meta in sorted(pkgs.items()):
        if not path:
            continue
        name = path.split("node_modules/")[-1]
        pj = node_modules.parent / path / "package.json"
        lic, url = None, ""
        if pj.is_file():
            data = json.loads(pj.read_text(encoding="utf-8"))
            lic = data.get("license")
            if isinstance(lic, dict):
                lic = lic.get("type")
            if not lic and isinstance(data.get("licenses"), list):
                lic = " OR ".join(x.get("type", "") for x in data["licenses"] if isinstance(x, dict))
            repo = data.get("repository")
            url = repo.get("url", "") if isinstance(repo, dict) else (repo or data.get("homepage", ""))
        elif meta.get("optional"):
            continue  # a platform build not installed here (another OS's binary)
        out.append({
            "ecosystem": "npm", "name": name, "version": meta.get("version", ""),
            "licence": normalise(lic or meta.get("license")), "url": _clean_url(url),
            "shipped": path in shipped,
            "where": "admin and screen runtime (bundled JavaScript/CSS)" if path in shipped else "build and test tools",
        })
    # The same package at two versions is listed twice; the same version once.
    seen, uniq = set(), []
    for e in out:
        k = (e["name"], e["version"])
        if k in seen:
            continue
        seen.add(k)
        uniq.append(e)
    return uniq


def _clean_url(url: str) -> str:
    url = (url or "").strip()
    url = re.sub(r"^git\+", "", url)
    url = re.sub(r"^git://", "https://", url)
    url = re.sub(r"^ssh://git@", "https://", url)
    url = re.sub(r"\.git$", "", url)
    if url.startswith("github:"):
        url = "https://github.com/" + url[7:]
    elif re.match(r"^[\w.-]+/[\w.-]+$", url):
        url = "https://github.com/" + url
    return url


# --- pip --------------------------------------------------------------------

PIP_DUMP = r"""
import json, sys
from importlib import metadata
out = {}
for d in metadata.distributions():
    m = d.metadata
    out[m["Name"].lower().replace("_", "-")] = {
        "version": m["Version"],
        "expression": m.get("License-Expression"),
        "license": m.get("License"),
        "classifiers": [c for c in (m.get_all("Classifier") or []) if c.startswith("License ::")],
        "url": m.get("Home-page") or next((u.split(",", 1)[1].strip() for u in (m.get_all("Project-URL") or [])
                                          if u.lower().startswith(("source", "homepage", "repository", "home"))), ""),
    }
json.dump(out, sys.stdout)
"""


def collect_pip(python: str) -> list[dict]:
    env = json.loads(subprocess.run([python, "-I", "-c", PIP_DUMP], capture_output=True, text=True, check=True).stdout)
    out = []
    for line in (ROOT / "backend/requirements.lock").read_text().splitlines():
        line = line.split("#")[0].strip()
        if not line or "==" not in line:
            continue
        name, version = line.split("==", 1)
        key = name.lower().replace("_", "-")
        meta = env.get(key)
        if meta is None:
            out.append({"ecosystem": "pip", "name": name, "version": version, "licence": "LicenseRef-Unknown",
                        "url": "", "shipped": True, "where": "server image (not installed where this ran)"})
            continue
        if meta["expression"]:
            lic = normalise(meta["expression"])
        else:
            cls = [CLASSIFIERS.get(c.split(" :: ")[-1]) for c in meta["classifiers"]]
            cls = [c for c in cls if c]
            lic = " OR ".join(dict.fromkeys(cls)) if cls else normalise(meta["license"])
        out.append({"ecosystem": "pip", "name": name, "version": meta["version"], "licence": lic,
                    "url": meta["url"] or f"https://pypi.org/project/{name}/", "shipped": True,
                    "where": "server image (Python)"})
    return out


# --- gradle -----------------------------------------------------------------

DEP_RE = re.compile(r"([A-Za-z0-9_.\-]+):([A-Za-z0-9_.\-]+)(?::([A-Za-z0-9_.\-+]+))?(?:\s*->\s*([A-Za-z0-9_.\-+]+))?")


def parse_dep_tree(text: str) -> set[tuple[str, str, str]]:
    coords = set()
    for line in text.splitlines():
        m = re.match(r"^[|\\+\- ]+---\s+(.*)$", line)
        if not m:
            continue
        body = m.group(1)
        if body.startswith("project ") or body.endswith("(c)") or body.endswith("(n)"):
            continue
        d = DEP_RE.match(body)
        if not d:
            continue
        g, a, v, resolved = d.groups()
        version = resolved or v
        if version:
            coords.add((g, a, version))
    return coords


NS = "{http://maven.apache.org/POM/4.0.0}"


def _pom(cache: Path, g: str, a: str, v: str) -> ET.Element | None:
    d = cache / g / a / v
    if not d.is_dir():
        return None
    for p in d.glob("*/*.pom"):
        try:
            return ET.parse(p).getroot()
        except ET.ParseError:
            return None
    return None


def _find(el: ET.Element, path: str) -> ET.Element | None:
    found = el.find("/".join(NS + p for p in path.split("/")))
    return found if found is not None else el.find(path)


def pom_licence(cache: Path, g: str, a: str, v: str, depth: int = 0) -> tuple[str, str]:
    root = _pom(cache, g, a, v)
    if root is None:
        return "LicenseRef-Unknown", ""
    url_el = _find(root, "url")
    url = (url_el.text or "").strip() if url_el is not None and url_el.text else ""
    lics = root.find(f"{NS}licenses")
    if lics is None:
        lics = root.find("licenses")
    names = []
    if lics is not None:
        for lic in list(lics):
            n = _find(lic, "name")
            u = _find(lic, "url")
            name = (n.text or "").strip() if n is not None and n.text else ""
            if not name and u is not None and u.text and "apache.org/licenses/LICENSE-2.0" in u.text:
                name = "Apache-2.0"
            if name:
                names.append(normalise(name))
    if names:
        return " OR ".join(dict.fromkeys(names)), url
    parent = _find(root, "parent")
    if parent is not None and depth < 6:
        pg, pa, pv = (_find(parent, k) for k in ("groupId", "artifactId", "version"))
        if pg is not None and pa is not None and pv is not None:
            lic, purl = pom_licence(cache, pg.text.strip(), pa.text.strip(), pv.text.strip(), depth + 1)
            return lic, url or purl
    return "LicenseRef-Unknown", url


def collect_gradle(deps: list[str], cache: Path) -> list[dict]:
    where: dict[tuple[str, str, str], set[str]] = {}
    for spec in deps:
        label, _, path = spec.partition("=")
        for c in parse_dep_tree(Path(path).read_text()):
            where.setdefault(c, set()).add(label)
    labels = {"app": "TV app (APK)", "tablet": "tablet app (APK)"}
    # A restored Gradle cache can hold the jars without their .pom files, which
    # would make every library "unknown". Fall back to the reviewed snapshot
    # (licensing/android-deps.json) for the same library and version.
    snapshot = {}
    snap = LICENSING / "android-deps.json"
    if snap.is_file():
        for e in json.loads(snap.read_text()):
            if e.get("ecosystem") == "gradle" and e.get("licence") != "LicenseRef-Unknown":
                snapshot[(e["name"], e["version"])] = (e["licence"], e.get("url", ""))
    out = []
    for (g, a, v), mods in sorted(where.items()):
        lic, url = pom_licence(cache, g, a, v)
        if lic == "LicenseRef-Unknown" and (f"{g}:{a}", v) in snapshot:
            lic, snap_url = snapshot[(f"{g}:{a}", v)]
            url = url or snap_url
        out.append({"ecosystem": "gradle", "name": f"{g}:{a}", "version": v, "licence": lic,
                    "url": url, "shipped": True,
                    "where": ", ".join(labels.get(m, m) for m in sorted(mods))})
    return out


# --- inventory and coverage -------------------------------------------------

#: Files that carry content someone else may own: each must be covered by an
#: inventory entry. Test fixtures and design comps are covered there too.
ASSET_GLOBS = ("*.ttf", "*.otf", "*.woff", "*.woff2", "*.ogg", "*.wav", "*.flac", "*.mp3",
               "*.tflite", "*.onnx", "*.png", "*.jpg", "*.jpeg", "*.webp", "*.gif", "*.svg", "*.ico")


def load_inventory() -> list[dict]:
    data = tomllib.loads((LICENSING / "inventory.toml").read_text(encoding="utf-8"))
    out = []
    for item in data.get("item", []):
        out.append({"ecosystem": item.get("kind", "asset"), "name": item["name"],
                    "version": item.get("version", ""), "licence": item["licence"],
                    "url": item.get("url", ""), "shipped": item.get("shipped", True),
                    "where": item.get("where", ""), "paths": item.get("paths", []),
                    "copyright": item.get("copyright", ""), "notes": item.get("notes", "")})
    return out


#: Build output and caches, skipped when there is no git to ask (a CI runner's
#: copy of the tree has no .git).
NOT_SOURCE = {"node_modules", "build", ".gradle", ".cxx", ".kotlin", "__pycache__", ".git",
              "test-results", "playwright-report", ".admin-crawl", ".venv", "dist", "out",
              "demo-assets"}  # tv-app/demo-assets: the apps' demo board, built by the android lanes


def tracked_files() -> list[str]:
    try:
        run = subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True, text=True)
    except OSError:  # no git here (a container, CI's runner lane): walk the tree
        run = None
    if run is not None and run.returncode == 0:
        return [f for f in run.stdout.split("\n") if f]
    out = []
    for p in ROOT.rglob("*"):
        rel = p.relative_to(ROOT)
        if not p.is_file() or NOT_SOURCE.intersection(rel.parts) or rel.as_posix().startswith("backend/homeframe/web/"):
            continue
        out.append(rel.as_posix())
    return out


def uncovered_assets(inventory: list[dict]) -> list[str]:
    files = tracked_files()
    globs = [g for item in inventory for g in item.get("paths", [])]
    missing = []
    for f in files:
        name = f.rsplit("/", 1)[-1]
        if not any(fnmatch(name.lower(), pat) for pat in ASSET_GLOBS):
            continue
        if not any(fnmatch(f, g) for g in globs):
            missing.append(f)
    return missing


def load_allowlist() -> dict[tuple[str, str], str]:
    data = tomllib.loads((LICENSING / "allowlist.toml").read_text(encoding="utf-8"))
    out = {}
    for e in data.get("exception", []):
        if not e.get("reason", "").strip():
            raise SystemExit(f"allowlist: {e.get('name')} has no reason")
        out[(e["ecosystem"], e["name"])] = e["reason"].strip()
    return out


# --- report -----------------------------------------------------------------

ECO_TITLES = {
    "npm": "JavaScript packages (npm)", "pip": "Python packages (server image)",
    "gradle": "Android libraries (TV and tablet apps)", "font": "Fonts", "media": "Sounds, images and icons",
    "model": "Machine-learning models", "vendored": "Code copied into this repository",
    "image": "Operating system and tools in our images", "asset": "Other assets",
}


def render(entries: list[dict], notes: list[str]) -> str:
    proj = project_licence()
    lines = [
        "# Third-party notices",
        "",
        f"Homeframe itself is licensed under {proj} (LICENSE). It includes, or its",
        "releases distribute, the third-party software, fonts, sounds and models",
        "below, each under its own licence. This file is generated by",
        "`scripts/third-party-notices.py` (docs/LICENSING.md); do not edit it by hand.",
        "",
    ]
    lines += [f"> {n}" for n in notes] + ([""] if notes else [])
    order = ["vendored", "font", "media", "model", "npm", "pip", "gradle", "image", "asset"]
    for eco in order:
        group = [e for e in entries if e["ecosystem"] == eco]
        if not group:
            continue
        shipped = [e for e in group if e["shipped"]]
        build = [e for e in group if not e["shipped"]]
        lines += [f"## {ECO_TITLES.get(eco, eco)}", ""]
        for title, rows in (("Shipped", shipped), ("Build and test tools only (not distributed)", build)):
            if not rows:
                continue
            if build:
                lines += [f"### {title}", ""]
            lines += ["| Name | Version | Licence | Where | Source |", "| --- | --- | --- | --- | --- |"]
            for e in sorted(rows, key=lambda r: (r["name"].lower(), r["version"])):
                extra = f" — {e['copyright']}" if e.get("copyright") else ""
                lines.append(f"| {e['name']}{extra} | {e['version']} | {e['licence']} | {e['where']} | {e['url']} |")
            lines.append("")
    lines += ["## Licence texts", "",
              "The full texts of the licences that require a copy to travel with the work.",
              ""]
    for name in ("OFL-1.1", "CC-BY-4.0", "Apache-2.0"):
        p = LICENSING / "texts" / f"{name}.txt"
        if p.is_file() and any(name in e["licence"] for e in entries if e["shipped"]):
            lines += [f"### {name}", "", "```text", p.read_text(encoding="utf-8").rstrip(), "```", ""]
    return "\n".join(lines).rstrip() + "\n"


# --- the apps' own notices ----------------------------------------------------

#: Each Android app's notices asset, and the words in an entry's `where` that
#: say the app ships it ("TV app (APK)", "screen runtime, TV app (themes)").
APP_NOTICES = {
    "tv": ("TV app", "tv-app/app/src/main/assets/licences.json"),
    "tablet": ("tablet app", "tv-app/tablet/src/main/assets/licences.json"),
}


def app_notices(app: str, entries: list[dict]) -> str:
    """The JSON an app's licences screen reads: what that app ships (not the
    project's own items), grouped as THIRD_PARTY_NOTICES.md groups them, with
    the licence texts that must travel with the work and the project's LICENSE."""
    label, _ = APP_NOTICES[app]
    mine = [e for e in entries if e.get("shipped", True) and label in e.get("where", "")
            and e["licence"] != "LicenseRef-Project"]
    order = ["vendored", "font", "media", "model", "gradle"]
    sections = []
    for eco in order:
        rows = sorted((e for e in mine if e["ecosystem"] == eco), key=lambda r: (r["name"].lower(), r["version"]))
        if rows:
            title = "Android libraries" if eco == "gradle" else ECO_TITLES[eco]
            sections.append({"title": title, "items": [
                {k: e.get(k, "") for k in ("name", "version", "licence", "copyright", "url")} for e in rows]})
    texts = []
    for name in ("Apache-2.0", "OFL-1.1", "CC-BY-4.0"):
        p = LICENSING / "texts" / f"{name}.txt"
        if p.is_file() and any(name in e["licence"] for e in mine):
            texts.append({"licence": name, "text": p.read_text(encoding="utf-8").rstrip()})
    doc = {
        "app": label,
        "generated_by": "scripts/third-party-notices.py apps (docs/LICENSING.md); do not edit by hand",
        "project": {"name": "Homeframe", "licence": project_licence(), "text": project_text()},
        "sections": sections,
        "texts": texts,
    }
    return json.dumps(doc, indent=1, ensure_ascii=False) + "\n"


def project_text() -> str:
    """The project's own notice for the apps' licences screens: NOTICE (Apache-2.0
    section 4(d) asks that it travel with the work; it carries the copyright
    line), then LICENSE. MIT has no NOTICE and keeps its copyright in LICENSE."""
    licence = (ROOT / "LICENSE").read_text(encoding="utf-8").rstrip()
    notice = ROOT / "NOTICE"
    if notice.is_file():
        return notice.read_text(encoding="utf-8").rstrip() + "\n\n" + licence
    return licence


def apps_entries(snapshot: Path | None = None) -> list[dict]:
    """What the apps ship, as the snapshot (default: the committed one) and inventory say."""
    return json.loads((snapshot or LICENSING / "android-deps.json").read_text()) + load_inventory()


def check(entries: list[dict], allow: dict, uncovered: list[str]) -> list[str]:
    problems = []
    for e in entries:
        if not e["shipped"] or allowed(e["licence"]):
            continue
        if (e["ecosystem"], e["name"]) in allow:
            continue
        problems.append(f"{e['ecosystem']}: {e['name']} {e['version']} is {e['licence']} "
                        f"({denied_reason(e['licence'])}), shipped in {e['where']}")
    for f in uncovered:
        problems.append(f"asset: {f} is not covered by licensing/inventory.toml")
    used = {(e["ecosystem"], e["name"]) for e in entries}
    present = {e["ecosystem"] for e in entries}
    for k in allow:
        # Only for what this run collected: a run without pip cannot tell
        # whether a pip exception is still needed.
        if k[0] in present and k not in used:
            problems.append(f"allowlist: {k[0]} {k[1]} is no longer used; remove its exception")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("npm"); p.add_argument("--node-modules", default=str(ROOT / "frontend/node_modules")); p.add_argument("-o", required=True)
    p = sub.add_parser("pip"); p.add_argument("--python", default=sys.executable); p.add_argument("-o", required=True)
    p = sub.add_parser("gradle"); p.add_argument("--deps", action="append", required=True); p.add_argument("--cache", required=True); p.add_argument("-o", required=True)
    p = sub.add_parser("report"); p.add_argument("--in", dest="inputs", action="append", default=[])
    p.add_argument("--out", default=None); p.add_argument("--check", action="store_true")
    p.add_argument("--android", type=Path, default=None)
    p = sub.add_parser("apps"); p.add_argument("--check", action="store_true")
    p.add_argument("--android", type=Path, default=None); p.add_argument("--out-dir", type=Path, default=None)
    a = ap.parse_args()

    if a.cmd == "apps":
        entries, stale = apps_entries(a.android), []
        for app, (_, rel) in APP_NOTICES.items():
            want, path = app_notices(app, entries), (a.out_dir or ROOT) / rel
            if a.check:
                if not path.is_file() or path.read_text(encoding="utf-8") != want:
                    stale.append(rel)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(want, encoding="utf-8")
                print(f"apps: {app} -> {rel}")
        for rel in stale:
            print(f"LICENCE: {rel} is out of date; run scripts/third-party-notices.py apps")
        return 1 if stale else 0

    if a.cmd in ("npm", "pip", "gradle"):
        if a.cmd == "npm":
            nm = Path(a.node_modules)
            if not nm.is_dir():
                raise SystemExit(f"npm: {nm} is not installed (npm ci first)")
            data = collect_npm(nm)
        elif a.cmd == "pip":
            data = collect_pip(a.python)
        else:
            data = collect_gradle(a.deps, Path(a.cache).expanduser())
        Path(a.o).write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")
        unknown = sum(1 for e in data if e["licence"] == "LicenseRef-Unknown")
        print(f"{a.cmd}: {len(data)} packages ({sum(e['shipped'] for e in data)} shipped, {unknown} unknown) -> {a.o}")
        return 0

    entries: list[dict] = []
    have = set()
    for path in a.inputs:
        data = json.loads(Path(path).read_text())
        entries += data
        have |= {e["ecosystem"] for e in data}
    notes = []
    if "gradle" not in have:
        snap = a.android or LICENSING / "android-deps.json"
        entries += json.loads(snap.read_text())
        notes.append("Android libraries: licensing/android-deps.json, the TV and tablet apps' "
                     "release classpaths as CI resolves them.")
    for eco in ("npm", "pip"):
        if eco not in have:
            notes.append(f"{ECO_TITLES[eco]}: not collected in this run.")
    inventory = load_inventory()
    entries += inventory
    allow = load_allowlist()
    uncovered = uncovered_assets(inventory)
    if a.out:
        Path(a.out).write_text(render(entries, notes))
        print(f"report: {len(entries)} entries -> {a.out}")
    if a.check:
        problems = check(entries, allow, uncovered)
        for e in entries:
            if e["shipped"] and not allowed(e["licence"]) and (e["ecosystem"], e["name"]) in allow:
                print(f"allowed by exception: {e['ecosystem']} {e['name']} ({e['licence']})")
        if problems:
            print("\n".join("LICENCE: " + p for p in problems))
            print(f"third-party-notices: {len(problems)} problem(s); see docs/LICENSING.md")
            return 1
        print(f"third-party-notices: clean ({sum(e['shipped'] for e in entries)} shipped items checked, project licence {project_licence()})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
