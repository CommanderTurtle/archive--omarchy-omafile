## personal fork of chr0nzz's omafile

| choice | notes |
|---|---|
| bare-metal previewer | every image preview is decoded on demand — no per-image cache, one zoom rate, one pan position that's never rewritten. No ffprobe wait, no electron-style lag |
| transcode | context menu opens the installed `omarchy-transcode` in Omarchy's floating terminal, like Nautilus. The bin owns all choices and progress; selections run one file at a time |
| share any file as a link | enable Linkoder in Settings, set the Link and Make hosts, then choose link / safe / make. Open links with the system default, an installed app, or a custom command. Shift-click copies the fragment. The bundled JS runs locally in Bun or Node; no uploads or sibling checkouts. |
| 7-Zip | enable 7-Zip in Settings with the Arch `7zip` package installed. Use 7z-ex / 7z-co / 7z-vi to extract, compress or browse. Search member paths with **ripgrep**; Ctrl/Shift-select to copy or move out, or paste files into the current archive folder. Protected archives can be unlocked for reading; their encryption is never silently replaced. |
| omp + zed | agent: omp, editor: zeditor — menu buttons wired to your harness and editor; the change from issue #50 (https://github.com/chr0nzz/omarchy-omafile/issues/50), upstreamed as a setting in v1.4.3 |
| multi-select open | opening a multi-highlighted selection opens all of them, not just the one under the cursor; the "Open with" enter double-open is also fixed |
| large transfers | affected panes defer automatic updates until their last active transfer finishes; navigation and manual refresh remain available. Progress is coalesced and watcher batches are bounded |

```bash
omarchy plugin add https://github.com/CommanderTurtle/archive--omarchy-omafile.git --enable --yes
```

### [chr0nzz/omarchy-omafile](https://github.com/chr0nzz/omarchy-omafile) - visit for the upstream repo!
