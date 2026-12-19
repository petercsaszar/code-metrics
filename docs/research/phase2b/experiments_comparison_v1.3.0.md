| Experiment | Description | Baseline v1.0.0 | Corrected v1.1.0 | vs. pre-registered |
|---|---|---|---|---|
| EXP-1b | LCOM4 callee declared BEFORE caller, same semantics (true=1) | CMA0003 L1: Class 'C' has a high LCOM4 score (2 components) | CMA0003 L1: Class 'C' has a high LCOM4 score (1 components) | MATCH |
| EXP-1c | LCOM4 chain X calls Y calls Z, declared Z,Y,X (true=1) | CMA0003 L1: Class 'C' has a high LCOM4 score (3 components) | CMA0003 L1: Class 'C' has a high LCOM4 score (1 components) | MATCH |
| EXP-1d | LCOM4 star: A calls B and C; B,C declared first (true=1) | CMA0003 L1: Class 'C' has a high LCOM4 score (3 components) | CMA0003 L1: Class 'C' has a high LCOM4 score (1 components) | MATCH |
| EXP-1f | LCOM4 this.H() with H declared first (true=1) | CMA0003 L1: Class 'C' has a high LCOM4 score (2 components) | CMA0003 L1: Class 'C' has a high LCOM4 score (1 components) | MATCH |
| EXP-2a | positional record, one explicit method using both props (true=1) | CMA0003 L1: Class 'P' has a high LCOM4 score (8 components); CMA0004 L1: Class 'P' has a high LCOM5 score (1.05) | none | MATCH |
| EXP-2c | record struct | CMA0003 L1: Class 'Q' has a high LCOM4 score (7 components); CMA0004 L1: Class 'Q' has a high LCOM5 score (1.00) | none | MATCH |
| EXP-2d | record with NO explicit methods | CMA0003 L1: Class 'R' has a high LCOM4 score (7 components); CMA0004 L1: Class 'R' has a high LCOM5 score (1.17) | none | MATCH |
| EXP-4b | identical code placed in NON-canonical file b.cs (should be 3) | CMA0007 L1: 'C' has a high class coupling value (0) | CMA0007 L1: 'C' has a high class coupling value (3) | MATCH |
| EXP-4c | user part 'views/MainWindow.xaml.cs' + generated 'obj/.../MainWindow.g | none | CMA0003 L1: Class 'W' has a high LCOM4 score (2 components); CMA0004 L1: Class 'W' has a high LCOM5 score (1.00); CMA0007 L1: 'W' has a high class coupling value (0) | MATCH |
| EXP-4d | same, user file sorts first ('Views' < 'obj') | CMA0003 L1: Class 'W' has a high LCOM4 score (3 components); CMA0004 L1: Class 'W' has a high LCOM5 score (1.00); CMA0007 L1: 'W' has a high class coupling value (0) | CMA0003 L1: Class 'W' has a high LCOM4 score (2 components); CMA0004 L1: Class 'W' has a high LCOM5 score (1.00); CMA0007 L1: 'W' has a high class coupling value (0) | MATCH |
| EXP-6 | CC by member kind: ctor, get, set, expr-bodied prop, indexer, operator | CMA0006 L2: Method 'C' has a high cyclomatic complexity (3); CMA0006 L3: Method 'get' has a high cyclomatic complexity (2); CMA0006 L3: Method 'set' has a high cyclomatic complexity (3); CMA0006 L8: Method 'M' has a high cyclomatic complexity (3) | CMA0006 L2: Method 'C' has a high cyclomatic complexity (3); CMA0006 L3: Method 'get' has a high cyclomatic complexity (2); CMA0006 L3: Method 'set' has a high cyclomatic complexity (3); CMA0006 L4: Method 'P2' has a high cyclomatic complexity (3); CMA0006 L5: Method 'this' has a high cyclomatic complexity (2); CMA0006 L8: Method 'M' has a high cyclomatic complexity (3) | MATCH |
| EXP-7b | switch EXPRESSION with discard arm, same logic (consistent would be 3) | CMA0006 L1: Method 'M' has a high cyclomatic complexity (4) | CMA0006 L1: Method 'M' has a high cyclomatic complexity (3) | MATCH |
| EXP-7c | patterns and/or, when guards, catch-when, ??=  (what is counted?) | CMA0006 L1: Method 'M' has a high cyclomatic complexity (5) | CMA0006 L1: Method 'M' has a high cyclomatic complexity (10) | MATCH |
| B-3 | same, inner statements packed on ONE line (formatting-sensitive: 0.05) | CMA0001 L1: Method 'M' has a high bumpy road score (0.05) | CMA0001 L1: Method 'M' has a high bumpy road score (0.21) | MATCH |
| B-4 | B-1 wrapped in lock (nesting hidden) | none | CMA0001 L1: Method 'M' has a high bumpy road score (0.21) | MATCH |
| B-4b | logic inside using block (hidden) | none | CMA0001 L1: Method 'M' has a high bumpy road score (0.54) | MATCH |
| B-4c | same logic without using (hand: 2 bumps, area 1 each: 2*(1+ln2)/18.9 = | CMA0001 L1: Method 'M' has a high bumpy road score (0.18) | CMA0001 L1: Method 'M' has a high bumpy road score (0.54) | MATCH |
| B-6 | top-level try{ if{..} } (try counts as a level; hand 0.05) | CMA0001 L1: Method 'M' has a high bumpy road score (0.05) | CMA0001 L1: Method 'M' has a high bumpy road score (0.16) | MATCH |
| B-7 | 'keyboard' switch, 4 cases each with one if (hand 4*(1+ln4)/18.9=0.51) | CMA0001 L1: Method 'M' has a high bumpy road score (0.51) | CMA0001 L1: Method 'M' has a high bumpy road score (1.01) | MATCH |
| B-8 | two bumps, 2 lines each (hand 4*(1+ln2)/18.9=0.36) | CMA0001 L1: Method 'M' has a high bumpy road score (0.36) | CMA0001 L1: Method 'M' has a high bumpy road score (0.54) | MATCH |
| B-10 | else-if chain, nested if in each of 3 branches (hand 3*(1+ln3)/18.9=0. | CMA0001 L1: Method 'M' has a high bumpy road score (0.33) | CMA0001 L1: Method 'M' has a high bumpy road score (1.00) | MATCH |

Experiments: 49; changed: 21; unchanged: 28; prediction mismatches: 0 []
