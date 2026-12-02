# Publishing this project on GitHub

This folder is ready for a single public repository: **api-incident-investigator**.

1. Review all files for anything you do not intend to publish. This repository contains only fictional NorthStar Electronics / synthetic log data. Do not add real customer, employer, or API account data.
2. On GitHub, choose **Add file → Upload files**. Upload the *contents* of this extracted folder, not the enclosing ZIP. Keep the file names unchanged.
3. In particular, preserve **`reference_original.html`**, **`demo_api_logs.csv`**, and **`northstar_black_friday_2026.csv.gz`** (the last file is a compressed gzip CSV; don't rename it to `.csv`).
4. Include all Python modules, `requirements.txt`, the tests, synthetic data files, `README.md`, `CASE_STUDY.md`, `DEMO_SCRIPT.md`, the screenshot, and the sample PDF. Include `.gitignore` if your file picker shows it.
5. Verify that your README renders at the repository root and its run instructions work on a clean copy.
6. Test locally using `python -m pip install -r requirements.txt`, `python -m pytest -q`, and `python dashboard.py`. The local web address is `http://127.0.0.1:8502`. It is not a public demo URL.
7. Never upload `.env`, `secrets.toml`, live tokens, private banking material, or real user logs.

**If files are already staged in GitHub's browser upload screen:** remove previously selected copies of `web_portal.py`, `dashboard.py`, `README.md`, `test_web_portal.py`, and the renamed HTML file, then select the corrected copies from this folder. Easiest: cancel that uncommitted upload and start again with this clean folder.

**Transparency:** The project was developed with AI-assisted coding and automated testing. All business names and numbers are part of a fictional case study.
