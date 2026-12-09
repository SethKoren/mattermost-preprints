# Mattermost Preprints

Announce your group's new arXiv papers in a Mattermost channel. Find them by **report number**, **author affiliation**, or **either**. GitHub runs the searches, so nobody needs to leave a laptop on.

**No report numbers at your institute?** Set `"match": "affiliation"` and enter the names your institute uses on [INSPIRE](https://inspirehep.net/). You can try a preview without a Mattermost account or any credentials.

## Setting this up with an AI assistant?

Give your assistant the link to this repository and the following prompt. Two or three real paper IDs are especially helpful. You can do the whole setup through the first preview without sharing any passwords or webhook URLs.

> Help me adapt https://github.com/SethKoren/mattermost-preprints for my research group. Read AGENTS.md and follow its setup instructions. Ask me for a few papers we would want and one we would exclude. Work in my own copy. Figure out the right report prefixes or affiliation spellings, test them on those papers, and show me what would have been posted recently. Stop before sending anything or enabling automatic posts.

Prefer doing it yourself? [Jump to the setup steps](#set-up-your-group-in-github).

### What a post looks like

> **A very small correction to a very large universe** — EXAMPLE-TH-2026-07<br>
> astro-ph.CO · Cross-listed in hep-ph
>
> **A. Researcher**, B. Collaborator
>
> arXiv · PDF · INSPIRE
>
> The paper's abstract appears here, including inline LaTeX.

The example is fictional. Real posts have clickable links, bold names for matching affiliations, and one message per paper. You can omit the abstract.

## Set up your group in GitHub

1. **Fork** this repository. Work in your copy from here on. Open **Actions** and enable workflows if GitHub prompts you. Check that **Preprints** itself is enabled too.
2. **Choose your papers.** Open [group.json](group.json), click the pencil, change the settings and commit to your default branch. The example below selects papers by affiliation alone. Replace the two names with spellings from a few of your group's INSPIRE records.
3. **Pick a starting date.** In **Settings → Secrets and variables → Actions → Variables**, add a repository variable named `START_DATE` in `YYYY-MM-DD` format. Choose the earliest preprint date you want to announce. Yesterday is a reasonable start if today's arXiv papers were submitted yesterday. Allow extra days after a weekend.
4. **Preview.** Go to **Actions → Preprints → Run workflow**, leave **preview** selected and run it. Open the run, then **search → Preview** to see the messages. No messages are sent. You can omit the starting date for a wider preview.
5. **Connect your channel.** In Mattermost, create an [incoming webhook](https://developers.mattermost.com/integrate/webhooks/incoming/) and **lock it to the intended channel**. Choose the bot name and picture there if your server permits. In GitHub, return to **Settings → Secrets and variables → Actions → Secrets** and save the URL as a **repository secret** named `MATTERMOST_WEBHOOK`. Never paste it into a file, issue, or variable.
6. **Go live when ready.** Run **Preprints** with **send** for a single live check. It searches again, so newly indexed papers can appear. For automatic hourly checks, add a repository **variable** named `AUTO_POST` with value `true`. Remove it to stop future scheduled sends. Cancel any already-running send separately.

That's it. Both manual and automatic sends need `START_DATE`. Forking alone sends nothing.

## Example for a group without report numbers

```json
{
  "report_prefixes": [],
  "affiliations": ["Example University", "Example U."],
  "match": "affiliation",
  "primary_categories": ["hep-th", "hep-ph", "astro-ph.CO", "gr-qc"],
  "check_first_page": false,
  "lookback_days": 10,
  "max_posts": 5,
  "include_abstract": true
}
```

| Set `match` to | A paper qualifies when |
| --- | --- |
| `report` (default) | It has a matching report number. Affiliations only control bold names. |
| `affiliation` | At least one author has a matching affiliation on this paper. |
| `either` | Either condition holds. A paper satisfying both appears once. |
| `both` | Both conditions hold. |

- **Report numbers.** Give prefixes such as `["CERN-TH", "EXAMPLE-PH"]`, without a trailing dash or wildcard. The usual formats are a prefix followed by numeric components, e.g. `CERN-TH-2026-123` or `EXAMPLE-PH/26/04`. The optional `year_in_pdf_search` setting in the CERN example narrows expensive full-text searches to nearby years. Remove it or set it to `false` unless your numbers start with `PREFIX-YYYY`. Unusual alphanumeric schemes may need changes to `report_pattern`.
- **Affiliations.** Supply alternatives as separate strings. The bot compares whole words, ignoring case and most punctuation, against both standardized and raw affiliations on each author. A university name includes its departments. Use a more specific phrase to narrow it down. Acknowledgements, email addresses alone and current staff lists do not qualify. Short aliases can be ambiguous.
- **Categories.** Use `[]` for all primary categories. Otherwise the first category supplied by INSPIRE must match. Cross-lists are displayed but cannot qualify a paper. Use `math-ph` for `math.MP`.
- **Late papers.** Every run revisits the last `lookback_days` calendar days in UTC (1–60), bounded by `START_DATE`. The date is the INSPIRE preprint date, falling back to its earliest date. This can precede announcement day. Increase the window after downtime. GitHub schedules can run late or be disabled after prolonged inactivity. Check the Actions tab occasionally.
- **Volume.** If more than `max_posts` new papers match (1–25), a live run sends none. Preview them, then narrow the filters or raise the limit. Author lists are capped at 35. Very long abstracts are omitted intact.

## What can slip through?

This works best in fields covered by INSPIRE. It searches **INSPIRE candidates**, so an absent record, missing affiliation, variant spelling or late indexing outside the window can cause a miss. Compare the preview with a few known papers before relying on it.

With `check_first_page` enabled, report searches also use the INSPIRE full-text index to find candidates. For a candidate lacking a matching indexed number, the bot can confirm a standalone number in the arXiv PDF header. A citation in the body is insufficient. Scans, unusual layouts and unavailable PDFs can defeat this check. It never crawls every arXiv PDF. **Affiliations come from INSPIRE only**, including for joint appointments. Math rendering depends on your Mattermost version and the authors' TeX.

## Privacy, duplicates and recovery

- Public forks expose settings, workflow logs, previews and announced arXiv IDs. For private operation, copy the files into a new private repository. Only grant write access to trusted maintainers. The webhook permits posting and belongs only in Actions secrets.
- The search runs separately from delivery and never receives the webhook. Delivery uses GitHub's temporary token to update [deliveries.json](deliveries.json) on the default branch. Repository rules must allow those writes. A failed reservation prevents sending. The Mattermost server must be reachable over HTTPS from GitHub's runners.
- The file tracks arXiv IDs per repository, ignoring version changes. **Use one destination per copy.** Switching hooks preserves history, so papers sent to a test channel will be skipped in production. Use a separate copy for live testing if you need both. Preserve history across updates and migrate the repository key if you rename the fork.
- If a run stops with **pending**, pause automatic sends and check the channel for that ID. If present, change its value to `"posted"`. If definitely absent, remove just that entry to retry. To suppress it permanently, use `"skip"`. Commit the correction, preview, then resume. If unsure, leave it pending. This avoids blindly retrying after a lost confirmation.

## Local preview and tests

Python 3.9+ and the standard library suffice for metadata. Install Poppler (`pdftotext`) for PDF checks. GitHub Actions handles this automatically.

```sh
python3 inspect_paper.py 1207.7214  # substitute a known example, even an older one
python3 papers.py               # read-only search, ignores delivery history
python3 -m unittest -v           # offline tests, simulated delivery
python3 check_inspire.py        # live read-only checks using CERN as a reference
```

The [Tests workflow](.github/workflows/tests.yml) exercises matching, formatting, PDF extraction and delivery safeguards. Only the [Preprints workflow](.github/workflows/preprints.yml) can send. No separate server or paid API key is required.

[MIT license](LICENSE)
