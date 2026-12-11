# 🧫 Lab Job Scout · Singapore

A daily-updated dashboard of **hands-on lab jobs in Singapore** for a molecular biologist with an
**immunology** focus: Research Assistant / Associate / Officer, Research Fellow, Scientist, Lab Technologist.

**Live site:** https://sommon4.github.io/sg-lab-job-scout/

## What it does

| Feature | How |
|---|---|
| Daily refresh | GitHub Action at 07:11 SGT, backup at 12:37 SGT (`.github/workflows/daily.yml`). Manual run: *Actions → Daily job scout → Run workflow*. |
| Sources read automatically | MyCareersFuture (government portal, salary always shown), NUS Careers, A*STAR Careers, SingHealth Careers (SGH, KKH, NCCS, NNI, Duke-NUS…), NHG Health Careers, NTU Workday (best effort). |
| No-PhD filter | Removes postdoc / Research Fellow titles and posts that accept only a PhD (`exclude_titles`, `exclude_phd_only` in `scraper/config.json`). |
| Relevance filter | Scores each post for immunology words, molecular-biology techniques and hands-on lab words; drops non-lab titles. Edit `scraper/config.json`. |
| Job analysis | Salary, contract, degree, years of experience, techniques (flow cytometry, ELISA, CRISPR, cell culture, in vivo…), hands-on level, applications/views (MyCareersFuture). |
| Salary vs market | Compares each job with the 25th–75th percentile of similar MyCareersFuture posts from the last 180 days. |
| Pros / cons | Rule-based for every job. Optional AI summary (add secret `ANTHROPIC_API_KEY`). |
| Freshness | New jobs get a NEW badge; missing jobs are re-checked one by one and marked *closed* only when the page is gone or expired. Flash-news ticker shows new, closing-soon and re-opened jobs. |
| Tracker | ☆ pin jobs, set status (Interested → Applied → Interview → Offer), add notes. Saved in the browser; export/import as JSON. |
| Workplace reviews | Glassdoor / Jobstreet ratings for main employers (captured by hand in `data/workplaces.json`) plus Glassdoor and Reddit search links for every employer. |

## Limits

* LinkedIn, Jobstreet, Indeed, Glassdoor and Reddit block automatic reading. The dashboard links to ready-made searches instead (tab *More job sites* and each job's *Workplace reviews* box).
* Pins live in one browser. Use *Export pins* to move them.
* GitHub pauses scheduled workflows in a repository with no activity for 60 days. The daily data commit normally keeps it active; if the run stops, open *Actions* and enable the workflow again.

## Run locally

```bash
pip install requests
python scraper/scout.py
python -m http.server 8000   # open http://localhost:8000
```
