# Synthetic fixtures

Everything in this directory is **invented**. It exists so tests and CI can
exercise the pipeline end to end without touching a real vault.

Rules for anything added here:

- Invented names, places, products and numbers only. No real people, no real
  companies, no real addresses, no real hostnames or IP addresses.
- Every note carries `synthetic: true` in its frontmatter and the word
  `SYNTHETIC` in its body, so a leak is obvious during review.
- Multilingual by design (French, English, German, Spanish, Italian, plus a
  mixed document) because tokenisation, chunking and retrieval are tested
  across languages.
- `questions.json` lists retrieval expectations: a question, the note that
  should be retrieved, and whether the corpus is supposed to contain the
  answer at all (the "missing answer" case must stay missing).
