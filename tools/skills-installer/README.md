# Skills installer (`codenovo-skills`)

[中文说明](README_zh.md)

Copies Codenovo's bundled Skill library onto a machine — into Claude Code, into
an Codenovo data directory, or into any directory named on the command line.

The latest npm release, `@codenovo-community/codenovo-skills@0.3.0`, contains 604 Skills: 43 curated +
561 pinned bioSkills. These commands fix the package version:

```bash
npx @codenovo-community/codenovo-skills@0.3.0 list
npx @codenovo-community/codenovo-skills@0.3.0 install --all                  # v0.3.0: 43 curated Skills
npx @codenovo-community/codenovo-skills@0.3.0 install --collection bioskills # v0.3.0: 561 pinned recipes
npx @codenovo-community/codenovo-skills@0.3.0 install alphafold2 boltz --target claude
npx @codenovo-community/codenovo-skills@0.3.0 installed
npx @codenovo-community/codenovo-skills@0.3.0 uninstall --all
```

`npx @codenovo-community/codenovo-skills <command>` uses the latest npm release. To use the current
repository catalog instead (614 Skills: 53 curated + 561 bioSkills), run the
GitHub form, which follows the default branch:

```bash
npx github:Codenovo-Community/Codenovo install --all                  # the 53 curated Skills
npx github:Codenovo-Community/Codenovo install --collection bioskills # the 561 pinned recipes
```

## Files

| File | Responsibility |
| --- | --- |
| `cli.mjs` | Argument parsing and the four commands. The only file with a shebang, and the target of the root `package.json`'s `bin`. `--quiet` drops progress chatter and never the answer — the listing, and a `--dry-run` plan, are the deliverable rather than chatter. |
| `catalog.mjs` | Discovery and frontmatter. Restates the Python loader's rule — a directory is a Skill when it holds `SKILL.md`, and a collection when it holds `COLLECTION.json` with its members one level below — so no directory name is hardcoded on either side. A requested name is matched against both the declared frontmatter names and the directory names, and where the two collide the directory wins: only directory names are guaranteed unique, and a name you can see on disk must select its own directory rather than whichever entry happened to claim it as a frontmatter name. |
| `source.mjs` | Where the Skill tree comes from: a checkout that already has `skills/`, or the source tarball at codeload.github.com, cached per ref. |
| `targz.mjs` | A gzip + POSIX-tar reader with no dependencies, including the path validation that keeps a remote archive from writing outside the extraction root. |
| `install.mjs` | Targets, copying, the `.codenovo-skills.json` manifest, and uninstall. |
| `selftest.mjs` | The gate. Covers extraction safety, discovery against this repository's real tree, and the install/overwrite/uninstall decisions. |
| `check_package.mjs` | The second gate, deliberately separate: does `npm pack` still produce a package with the CLI and the Skills in it? A `files` glob that stopped matching publishes a working command with nothing to install. |

## What it refuses to do

Three refusals carry most of this command's value, because each of them is a
way an installer can quietly destroy work that is not its own:

- **It will not overwrite a Skill you have edited.** Every installed file's
  SHA-256 is recorded, so "a copy we wrote" is distinguishable from "a copy you
  changed" and from "a directory that was already there". `--force` overrides,
  and says which files it is overriding.
- **It will not delete a file it did not write.** `uninstall` removes exactly
  the manifest's files and prunes the directories that end up empty; an extra
  file you added blocks removal rather than being swept up with it.
- **It will not extract an archive member that escapes the target.** Absolute
  paths, `..` segments, drive letters, and NUL bytes are rejected outright, and
  a symlink or hardlink member aborts the extraction rather than being skipped —
  a silent skip would report a complete tree it had not produced.

## Provenance

An install records where its bytes came from. For a download that is the ref
requested, the URL, and the SHA-256 of the tarball actually received — not a
commit SHA, because resolving a branch to a commit would be a second request
whose answer nothing here checks against the archive it unpacked. Pass
`--ref <commit-sha>` for an install that is reproducible by construction.

## Where this fits

For an Codenovo user this command is mostly redundant: a wheel built from this
checkout ships all 614 Skills, and `codenovo/skills_loader/loader.py` gives a bundled Skill
precedence over a same-named one in `<data_dir>/user-skills`. Its reason to
exist is the other direction — putting these recipes in front of an agent that
is not Codenovo.
