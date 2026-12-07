#!/usr/bin/env python3
"""Build an AltStore / SideStore source (apps.json) and a landing page.

For every app in config.json the script lists the GitHub releases of its
repository, picks the newest releases that carry an unsigned IPA, reads the
Info.plist inside each IPA and writes one `versions` entry per build.

Builds already listed in apps.json are reused, so each IPA is downloaded
only once. Version, build number, bundle ID, minimum iOS version and the
privacy usage strings always come from the IPA itself, which keeps the
source in step with what AltStore and SideStore actually install.

Usage: python3 scripts/build_source.py [--out-dir DIR]
Environment: GITHUB_TOKEN (optional, raises the GitHub API rate limit).
"""

from __future__ import annotations

import argparse
import html
import io
import json
import os
import plistlib
import re
import sys
import tempfile
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API = "https://api.github.com"
USER_AGENT = "eabusham2-altsource-builder"


def http_get(url: str, accept: str = "application/vnd.github+json") -> bytes:
    headers = {"User-Agent": USER_AGENT, "Accept": accept}
    token = os.environ.get("GITHUB_TOKEN")
    if token and urllib.parse.urlparse(url).hostname == "api.github.com":
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=120) as response:
        return response.read()


def fetch_releases(repo: str) -> list[dict]:
    """Newest-first list of published releases for owner/repo."""
    data = json.loads(http_get(f"{API}/repos/{repo}/releases?per_page=50"))
    return [release for release in data if not release.get("draft")]


def download(url: str) -> bytes:
    return http_get(url, accept="application/octet-stream")


def read_ipa(blob: bytes) -> dict:
    """Return the metadata AltStore needs from an IPA's main Info.plist."""
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        plists = [
            name
            for name in archive.namelist()
            if re.fullmatch(r"Payload/[^/]+\.app/Info\.plist", name)
        ]
        if len(plists) != 1:
            raise ValueError(f"expected one app Info.plist, found {plists}")
        info = plistlib.loads(archive.read(plists[0]))
    privacy = {
        key: value
        for key, value in sorted(info.items())
        if key.startswith("NS") and key.endswith("UsageDescription") and isinstance(value, str)
    }
    return {
        "bundleIdentifier": info["CFBundleIdentifier"],
        "version": str(info["CFBundleShortVersionString"]),
        "buildVersion": str(info["CFBundleVersion"]),
        "minOSVersion": str(info.get("MinimumOSVersion", "")),
        "privacy": privacy,
    }


def release_notes(release: dict) -> str:
    """Short 'what's new' text: the release title plus its first paragraph."""
    title = (release.get("name") or release.get("tag_name") or "").strip()
    body = (release.get("body") or "").strip()
    first = body.split("\n\n", 1)[0].strip() if body else ""
    first = re.sub(r"[*_`]", "", first)
    text = f"{title}\n\n{first}".strip() if first else title
    return text[:600]


def existing_versions(path: Path) -> dict[str, dict]:
    """Map downloadURL -> version entry from a previous apps.json."""
    if not path.exists():
        return {}
    try:
        previous = json.loads(path.read_text())
    except json.JSONDecodeError:
        return {}
    known = {}
    for app in previous.get("apps", []):
        for version in app.get("versions", []):
            if version.get("downloadURL"):
                known[version["downloadURL"]] = {"app": app, "version": version}
    return known


def build_app(cfg: dict, source_cfg: dict, max_versions: int, cache: dict) -> dict | None:
    pattern = re.compile(cfg["assetPattern"])
    releases = [
        release
        for release in fetch_releases(cfg["repo"])
        if cfg.get("includePrereleases") or not release.get("prerelease")
    ]
    releases.sort(key=lambda release: release.get("published_at") or "", reverse=True)

    versions: list[dict] = []
    permissions = None
    seen: set[tuple[str, str]] = set()
    for release in releases:
        asset = next((a for a in release.get("assets", []) if pattern.search(a["name"])), None)
        if asset is None:
            continue
        url = asset["browser_download_url"]
        cached = cache.get(url)
        if cached and cached["version"].get("size") == asset["size"]:
            entry = dict(cached["version"])
            privacy = cached["app"].get("appPermissions", {}).get("privacy", {})
        else:
            meta = read_ipa(download(url))
            if meta["bundleIdentifier"] != cfg["bundleIdentifier"]:
                print(
                    f"skip {url}: bundle ID {meta['bundleIdentifier']} "
                    f"!= {cfg['bundleIdentifier']}",
                    file=sys.stderr,
                )
                continue
            entry = {
                "version": meta["version"],
                "buildVersion": meta["buildVersion"],
                "date": release["published_at"],
                "localizedDescription": release_notes(release),
                "downloadURL": url,
                "size": asset["size"],
            }
            if meta["minOSVersion"]:
                entry["minOSVersion"] = meta["minOSVersion"]
            privacy = meta["privacy"]
        key = (entry["version"], entry["buildVersion"])
        if key in seen:
            continue
        seen.add(key)
        if permissions is None:
            permissions = {"entitlements": [], "privacy": privacy}
        versions.append(entry)
        if len(versions) >= max_versions:
            break

    if not versions:
        print(f"no IPA releases found for {cfg['repo']}", file=sys.stderr)
        return None

    owner, name = cfg["repo"].split("/", 1)
    default_branch = cfg.get("branch", "main")
    icon = f"https://raw.githubusercontent.com/{owner}/{name}/{default_branch}/{cfg['iconPath']}"
    latest = versions[0]
    app = {
        "name": cfg["name"],
        "bundleIdentifier": cfg["bundleIdentifier"],
        "developerName": source_cfg["developerName"],
        "subtitle": cfg["subtitle"],
        "localizedDescription": cfg["localizedDescription"],
        "iconURL": icon,
        "tintColor": cfg["tintColor"],
        "category": cfg["category"],
        "appPermissions": permissions,
        "versions": versions,
        # Older AltStore builds and some other sideloading apps read these
        # app-level copies of the newest version.
        "version": latest["version"],
        "versionDate": latest["date"],
        "versionDescription": latest["localizedDescription"],
        "downloadURL": latest["downloadURL"],
        "size": latest["size"],
    }
    return app


def build_source(config: dict, previous_path: Path) -> dict:
    source_cfg = config["source"]
    cache = existing_versions(previous_path)
    apps = []
    for cfg in config["apps"]:
        app = build_app(cfg, source_cfg, config.get("maxVersionsPerApp", 5), cache)
        if app is None and any(v["app"].get("bundleIdentifier") == cfg["bundleIdentifier"] for v in cache.values()):
            # Keep the last good entry rather than dropping the app on a bad run.
            app = next(v["app"] for v in cache.values() if v["app"].get("bundleIdentifier") == cfg["bundleIdentifier"])
        if app is not None:
            apps.append(app)
    icon = apps[0]["iconURL"] if apps else None
    source = {
        "name": source_cfg["name"],
        "identifier": source_cfg["identifier"],
        "subtitle": source_cfg["subtitle"],
        "description": source_cfg["description"],
        "website": source_cfg["website"],
        "sourceURL": source_cfg["sourceURL"],
        "tintColor": source_cfg["tintColor"],
        "featuredApps": [
            bundle for bundle in source_cfg.get("featuredApps", [])
            if any(app["bundleIdentifier"] == bundle for app in apps)
        ],
        "apps": apps,
        "news": [],
    }
    if icon:
        source["iconURL"] = icon
    return source


def render_page(source: dict, repos: dict[str, str]) -> str:
    url = source["sourceURL"]
    quoted = urllib.parse.quote(url, safe="")
    esc = html.escape
    cards = []
    for app in source["apps"]:
        latest = app["versions"][0]
        cards.append(
            f"""      <article class="app">
        <img src="{esc(app['iconURL'])}" alt="" width="64" height="64">
        <div>
          <h3>{esc(app['name'])}</h3>
          <p>{esc(app['subtitle'])}</p>
          <p class="meta">Version {esc(latest['version'])} ({esc(latest['buildVersion'])}) · iOS {esc(latest.get('minOSVersion', '?'))}+ · {latest['size'] / 1_000_000:.1f} MB</p>
          <p class="links"><a href="{esc(latest['downloadURL'])}">Download IPA</a> · <a href="https://github.com/{esc(repos[app['bundleIdentifier']])}">Source code</a></p>
        </div>
      </article>"""
        )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{esc(source['name'])} · AltStore and SideStore source</title>
  <meta name="description" content="{esc(source['description'])}">
  <style>
    :root {{ color-scheme: light dark; --accent: {esc(source['tintColor'])}; }}
    body {{ font: 16px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; margin: 0 auto; max-width: 720px; padding: 24px 16px 48px; }}
    h1 {{ margin-bottom: 4px; }}
    .lead {{ margin-top: 0; opacity: .8; }}
    .buttons {{ display: flex; flex-wrap: wrap; gap: 8px; margin: 20px 0; }}
    .buttons a, .buttons button {{ background: var(--accent); border: 0; border-radius: 10px; color: #111; cursor: pointer; font: inherit; font-weight: 600; padding: 10px 14px; text-decoration: none; }}
    code {{ word-break: break-all; }}
    .app {{ display: flex; gap: 14px; padding: 14px 0; border-top: 1px solid color-mix(in srgb, currentColor 15%, transparent); }}
    .app img {{ border-radius: 14px; flex: none; }}
    .app h3 {{ margin: 0; }}
    .app p {{ margin: 2px 0; }}
    .meta {{ font-size: 14px; opacity: .7; }}
    .links a {{ color: var(--accent); }}
    footer {{ font-size: 14px; margin-top: 32px; opacity: .7; }}
  </style>
</head>
<body>
  <h1>{esc(source['name'])}</h1>
  <p class="lead">{esc(source['subtitle'])}</p>
  <div class="buttons">
    <a href="altstore://source?url={quoted}">Add to AltStore</a>
    <a href="sidestore://source?url={quoted}">Add to SideStore</a>
    <a href="livecontainer://source?url={quoted}">Add to LiveContainer</a>
    <button type="button" id="copy">Copy source URL</button>
  </div>
  <p>Source URL: <code id="url">{esc(url)}</code></p>
  <p>{esc(source['description'])}</p>
  <section>
    <h2>Apps</h2>
{chr(10).join(cards)}
  </section>
  <footer>
    Updated automatically from each app's GitHub releases. Source for this page:
    <a href="https://github.com/Eabusham2/altsource">github.com/Eabusham2/altsource</a>.
  </footer>
  <script>
    document.getElementById("copy").addEventListener("click", async (event) => {{
      try {{
        await navigator.clipboard.writeText(document.getElementById("url").textContent);
        event.target.textContent = "Copied";
      }} catch (error) {{
        event.target.textContent = "Copy failed";
      }}
    }});
  </script>
</body>
</html>
"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", type=Path, default=ROOT / "config.json")
    parser.add_argument("--out-dir", type=Path, default=ROOT)
    args = parser.parse_args()

    config = json.loads(args.config.read_text())
    out = args.out_dir
    out.mkdir(parents=True, exist_ok=True)
    source = build_source(config, out / "apps.json")
    if not source["apps"]:
        print("no apps built; leaving existing files untouched", file=sys.stderr)
        return 1

    for name, text in (
        ("apps.json", json.dumps(source, indent=2, ensure_ascii=False) + "\n"),
        ("index.html", render_page(source, {app["bundleIdentifier"]: app["repo"] for app in config["apps"]})),
    ):
        target = out / name
        with tempfile.NamedTemporaryFile("w", dir=out, delete=False, encoding="utf-8") as handle:
            handle.write(text)
        os.replace(handle.name, target)
    for app in source["apps"]:
        latest = app["versions"][0]
        print(f"{app['name']}: {latest['version']} ({latest['buildVersion']}), {len(app['versions'])} version(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
