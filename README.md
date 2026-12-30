# Otaku mappings

Links each anime on MyAnimeList to the same show on AniList, Kitsu, AniDB, Simkl, TheTVDB, TMDB, IMDb and Trakt, in one small SQLite file. Built for the [Otaku](https://github.com/Goldenfreddy0703/Otaku) Kodi add-on.

The file is rebuilt from its sources every day. A new release appears only when something changed and every check passed.

## Download

- Database: `https://github.com/avanbraeckel/otaku-mappings/releases/latest/download/anime_mappings.db`
- Version: `https://github.com/avanbraeckel/otaku-mappings/releases/latest/download/version.json`

Read `version.json` first. If its `content` equals the `content_hash` in the `meta` table of the file you have, you are up to date. `sha256` is for checking a fresh download. SQLite can change the file header when it opens a file, so don't compare `sha256` with a file that has been used.

## How it works

```
sources -> merge -> TMDB search -> SQLite file -> checks -> release
                                                    |
                                                    failed: open an issue, keep the last release
```

1. **Read** every source. If a download fails, the last good copy is used.
2. **Merge** by vote. For each ID, `config/overrides.json` wins, then the value most sources agree on, then the more direct source. Everything is rebuilt each time, so a fix in a source reaches the file by itself.
3. **Search TMDB** by title for shows without a TMDB ID, and only accept a clear match. The search covers airing, upcoming and recent TV, web and film entries.
4. **Check** before publishing: file structure, value types, duplicate IDs, unusual drops or changes since the last release, a list of known shows, and a live comparison with AniList. If AniList can't be reached, that comparison is skipped and a needs-attention issue opens (see below).

A show is included only if a source confirms its MyAnimeList ID.

Trakt IDs are a bonus: they are kept when a source has them, and losing them never blocks a release. Trakt also accepts the TMDB, TVDB and IMDb IDs, and every show with a Trakt ID here has at least one of those.

## Fixing a wrong ID

Fix it in the source if you can, since other projects benefit too. Otherwise add it to `config/overrides.json`:

```json
{
  "12345": {"anilist": 67890, "tvdb": null, "note": "Why this is right"}
}
```

`null` leaves the ID empty. Allowed keys: `anilist`, `kitsu`, `anidb`, `simkl`, `tvdb`, `tmdb_show`, `tmdb_movie`, `imdb`, `trakt`, plus `title`, `tvdb_season`, `media_type` and `note`.

## Running it

Needs Python 3.12 or newer, and nothing else.

```sh
python -m mappings            # writes dist/
python -m pytest              # needs pytest
```

Set `TMDB_API_KEY` to turn on the TMDB search.

## Looking after it

Two kinds of issue open automatically, both assigned to the owner:

- **`build-failure`:** a build was blocked or broke. Nothing from that run is in use, and Otaku keeps using the last release that passed. One issue is opened, repeat failures add a comment, and it closes itself when a build passes.
- **`needs-attention`:** the build published, but something is slowly rotting: a dead source, a refused TMDB key, or no AniList check. It opens once with the report, gets no daily comments, and closes itself when nothing needs attention anymore.

Other cases:

- **The report says too much changed at once:** look at the examples. If they are right, run *Build mappings* by hand with "Allow an unusually large change".
- **A bad release got out:**
  1. `gh workflow disable build.yml`, otherwise the next daily run republishes the bad data.
  2. Mark an older release as latest: `gh release edit <tag> --latest`.
  3. Fix the cause with an override, or by removing the bad source.
  4. `gh workflow enable build.yml`.
- **A source is gone for good:** remove it from `config/sources.json`, then adjust `config/limits.json` and `config/golden.json` so the checks match what is left.

Secrets: `TMDB_API_KEY` is optional. `HEARTBEAT_URL` is strongly recommended: it is called after each healthy run, and without it nobody notices if GitHub stops running the schedule.

## Sources and licence

The database is available under the [Open Database License 1.0](LICENSE-DATA), and the code under the [MIT License](LICENSE). IDs and titles stay under the terms of the sites they come from. Thank you to:

| Source | Licence |
|---|---|
| [animeApi](https://github.com/nattadasu/animeApi) | ODbL 1.0 |
| [Fribb/anime-lists](https://github.com/Fribb/anime-lists) | ODbL 1.0 |
| [Anime-Lists](https://github.com/Anime-Lists/anime-lists) | No licence stated |
| [anime-offline-database](https://github.com/cedya77/anime-offline-database), continuing [manami-project](https://github.com/manami-project/anime-offline-database) | ODbL 1.0 |
| [animap](https://github.com/cplieger/animap) | ODbL 1.0 |
| [AniBridge mappings](https://github.com/anibridge/anibridge-mappings) | MIT |
| [Wikidata](https://www.wikidata.org), through [QLever](https://qlever.dev) | CC0 |
| MyDubList - https://mydublist.com ([GitHub](https://github.com/Joelis57/MyDubList)) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |

animap notes that the MyAnimeList links it gets from AniDB stay under AniDB's [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/), see [animap](https://github.com/cplieger/animap).

This product uses the TMDB API but is not endorsed or certified by TMDB.
