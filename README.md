# ubuntu-3d-file-previews

GNOME Files (Ubuntu's file manager) that shows STEP, STP and STL models as rotating previews in the icon grid.

![Rotating previews in Files](docs/grid.gif)

## Install (Ubuntu)

```sh
git clone https://github.com/lukelmg/ubuntu-3d-file-previews.git && bash ubuntu-3d-file-previews/install.sh
```

The installer asks for your password for `apt` and for installing Files to `/opt/ubuntu-3d-file-previews`. On Ubuntu 26.04 it downloads a prebuilt GNOME Files 50.2.2, so the Files part takes seconds. Other Ubuntu versions build Files from source, which takes 10–20 minutes. The Python renderer packages (OpenCASCADE via `cadquery-ocp`, VTK) download several hundred MB on the first install. The installer prints progress for each step and writes a full log to `~/.local/share/step-spin/install.log`.

After installing, run `~/.local/share/step-spin/bin/nautilus -q` once. This quits any Files window still running the old code, so the next Files window you open is the patched build.

## Settings

To open the settings:

- **From the app grid:** press the Super (Windows) key, type `ubuntu-3d-file-previews`, and press Enter.
- **From a terminal:** run `~/.local/share/step-spin/bin/step-spin-settings`.

Changes take effect immediately. Previews already shown update the next time their folder is opened.

| Setting | Default | Notes |
| --- | --- | --- |
| Rotating previews | On | Off shows the normal file icon |
| Resolution | 512 px | 256 or 512 px per frame |
| Frame rate | 60 fps | 30 or 60 fps |
| Ambient occlusion | On | Darkens gaps; changing it renders again |
| Largest file | 256 MB | 16–512 MB |
| Image cache size | 256 MB | 128–4096 MB; oldest images removed first |
| Clear preview images | — | Deletes the cache (previews rebuild on next view) |

1024 px frames are not offered: the 30×24 atlas would exceed the 16384 px GPU texture limit.

## Uninstall

```sh
bash ubuntu-3d-file-previews/uninstall.sh
```

This restores the system Files, removes the renderer service and caches, and deletes `/opt/ubuntu-3d-file-previews`.

## License

GPL-3.0-or-later, matching GNOME Files. See `LICENSE`.
