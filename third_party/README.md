# third_party

[中文说明](README_zh.md)

Source trees Codenovo pins as git submodules. They are not part of the `codenovo` wheel and the core never needs them.

| Entry | What it is |
| --- | --- |
| [`OpenMHS`](OpenMHS) | [OpenMHS](https://mhs.codenovo.org), the open-source Model Hardware Standard: the SDK (`MHS/sdk/src`, import `mhs`), the Codenovo reference host (`integration/codenovo`, import `codenovo_mhs`) and the device market (`MHS/drivers`: 799 devices, 315 hardware devices on fake backends and 484 simulations, 215 of the simulations with a record of their real upstream simulator). Pinned to commit `9da319f316a2ba998af719bbd1b7e936d1d4eb8d`, the commit this Codenovo version is tested with. `codenovo/mhs_lab/openmhs.py` finds it automatically, so no `PYTHONPATH` is needed. |

Fetch it with `git clone --recursive` or, in an existing checkout, `git submodule update --init third_party/OpenMHS`.
Installations without the submodule run `codenovo lab setup`, which clones that same commit into
`~/.codenovo/openmhs`. See [docs/openmhs.md](../docs/openmhs.md).
