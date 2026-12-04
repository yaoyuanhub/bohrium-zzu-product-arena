# Minimal runnable example

From the directory containing SKILL.md:

```sh
python -B scripts/example.py --dir ./citation-demo
```

The command writes original inputs, runs prepare, selects two pieces of evidence from the generated cards, runs finish, and verifies the real output. Delete the example directory or choose a new path before repeating the command.

The synthetic example changes the covered group's recovery claim from 71% to 47%, places the citation at the end of that statement, and replaces bibliographic volume 2 with volume 7 using the source's masthead. Open `output/revised.md` and `output/field-evidence.json` in the example directory to inspect those changes. The article, DOI and study in the example are fictional.
