# MQElite 0.2.0 RC10

RC10 refines the autonomous recall policy after the first live Skill test.
That test correctly invoked MQElite and correctly refused to guess, but the
requested answer was a GUI setting that had never been stated in test-beta's
recorded conversation. The failure therefore exposed both a test-fixture
boundary and an opportunity to make lexical query formation more explicit.

The Skill now decomposes multi-part questions into at most three short surface-
form anchors. It never sends an entire natural-language question to MQElite's
lexical index, limits synonym fallback, and permits one bounded recent lookup
when a recent event is plausible. It stops rather than spraying speculative
queries.

The Skill also states the source boundary directly: persona-scoped transcript
recall cannot establish GUI settings, hidden runtime metadata, another
persona's history, or owner decisions never recorded in that persona's
conversation. This preserves useful autonomy without encouraging confident
inference from absent evidence.
