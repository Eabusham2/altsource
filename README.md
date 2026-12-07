# Eabusham2's AltStore and SideStore source

One source for all of my iPhone apps. Add it once and AltStore or SideStore installs the apps, signs them with your own Apple ID and tells you when a new build is out.

**Source URL:** `https://eabusham2.github.io/altsource/apps.json`

**One tap (open on your iPhone):**

- [Add to AltStore](altstore://source?url=https%3A%2F%2Feabusham2.github.io%2Faltsource%2Fapps.json)
- [Add to SideStore](sidestore://source?url=https%3A%2F%2Feabusham2.github.io%2Faltsource%2Fapps.json)
- [Add to LiveContainer](livecontainer://source?url=https%3A%2F%2Feabusham2.github.io%2Faltsource%2Fapps.json)

GitHub doesn't open app links from a README, so if a link above does nothing, use the [landing page](https://eabusham2.github.io/altsource/) or add the URL by hand: **Sources → + → paste the URL**.

## Apps

| App | What it is | Repository |
| --- | --- | --- |
| HorizonCamera | Camera with 360° Horizon Lock and Zoom Lock | [Eabusham2/HorizonCamera](https://github.com/Eabusham2/HorizonCamera) |
| TrueCamera | Camera whose on-device AI sets real exposure, focus and white balance | [Eabusham2/TrueCamera](https://github.com/Eabusham2/TrueCamera) |
| Motion Camera | Records silent clips when it sees sustained movement | [Eabusham2/MotionCamera](https://github.com/Eabusham2/MotionCamera) |
| PocketPilot | On-device assistant powered by Apple Foundation Models (iOS 26) | [Eabusham2/PocketPilot](https://github.com/Eabusham2/PocketPilot) |

## How updates work

[`update-source.yml`](.github/workflows/update-source.yml) runs every 6 hours, on every push and on demand (**Actions → Update source and deploy Pages → Run workflow**). It runs [`scripts/build_source.py`](scripts/build_source.py), which:

1. lists each app's GitHub releases and picks the newest ones with an `-unsigned.ipa` asset (up to 5 per app);
2. reads the version, build number, bundle ID, minimum iOS version and privacy usage strings from the `Info.plist` inside each IPA, so the source always matches what gets installed;
3. writes `apps.json` and `index.html`, commits them if anything changed, and deploys both to GitHub Pages.

Builds already in `apps.json` are reused, so each IPA is downloaded once.

GitHub pauses scheduled workflows in a public repository after 60 days without activity. If that happens, open the Actions tab and re-enable the workflow; any push also brings it back.

## Add another app

Add an entry to [`config.json`](config.json) with the app's `repo`, `bundleIdentifier`, name, subtitle, description, icon path, tint colour and category, then push. The app's releases need an IPA whose name ends in `-unsigned.ipa`.

## Licence

[MIT](LICENSE). Each app has its own licence in its repository.
