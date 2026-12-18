# trend-scout

Daily trend report for **YouTube** (Celebrity Religions channel) and two blogs: **hottopicsmagazine.com** (entertainment and pop culture news) and **whatreligionisinfo.com** (celebrity religion).

A cloud scheduled task runs `scout.py` every day at 11:30 AM Karachi time, checks the top picks by hand on Wikipedia, and commits the report here.

## Files

| File | What |
|---|---|
| `latest.md` | Today's report: start here |
| `latest.json` | Same data for scripts and sessions |
| `reports/YYYY-MM-DD.md` / `.json` | One per day, kept as history |
| `scout.py` | The scanner (standard library only) |

## Report sections

1. **Common**: trending on YouTube **and** in search → make a video **and** write an article, linking to each other.
2. **YouTube only**: trending videos that name a real person or topic → video only.
3. **Blog only**
   - **3a. Hot Topics Magazine**: entertainment and pop-culture search trends. ⚠ marks deaths, crimes and scandals (cover carefully, AdSense-sensitive).
   - **3b. whatreligionisinfo.com**: people with a religion on Wikipedia, with article status and the Shorts slot (Asia 14:00 UTC, US 23:00 UTC).

The top of each report has **Today's picks**, verified by the cloud run: the religion sentence and its source were read, and red-flag stories were removed.

## Sources

- Google Trends daily searches (US, GB, IN, PK)
- Wikipedia most-viewed pages and per-page spikes (HOT = on Google Trends and ≥3× normal Wikipedia views)
- YouTube trending charts (US, GB, IN, PK × Entertainment, Music, Film, Sports). Needs the `YOUTUBE_API_KEY` environment variable; without it the YouTube sections are empty.

## Using it from a session

```bash
/Users/apple/Naveed/YoutubeMCP/trends/sync.sh   # pull the newest report
```

Then read `latest.md` (or `latest.json`). Nothing here publishes anything: sessions decide what to write or film.
