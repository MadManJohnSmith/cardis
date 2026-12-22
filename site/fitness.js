window.FITNESS_HISTORY = /*__FITNESS_HISTORY__*/null;
// scripts/publish_fitness.py replaces the history token on the first line
// with the freshly rendered accepted-run document at publish time
// (byte-exact replacement, ADR-0003). Until then the page shows a
// graceful placeholder; the committed snapshot lives in git history.
window.HELDOUT_V2 = /*__HELDOUT_V2__*/null;
// scripts/publish_fitness.py also replaces this token with the latest row of
// fitness/heldout-v2/history.jsonl (parts never used in development).
// The locked headline figures of fitness/baselines.json, keyed by id (exact
// STEP among them); scripts/publish_fitness.py replaces the token.
window.BASELINES = /*__BASELINES__*/null;
